package main

// The gateway initiates HTTPS only. It does not expose the lab HTTP server,
// credentials, QR pairing or arbitrary URLs to Beintaskbot or its browsers.
import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"strings"
	"sync"
	"time"

	"go.mau.fi/whatsmeow/types"
	"sync/atomic"
	"wacalls/internal/unified"
	"wacalls/internal/voip/core"
	"wacalls/internal/voip/signaling"
	"wacalls/internal/wa"
)

type appGatewayConfig struct {
	CallHoursPath string                  `json:"call_hours_path"`
	Messaging     *managedMessagingConfig `json:"messaging,omitempty"`
	Managed       bool                    `json:"managed"`
	Endpoint      string                  `json:"endpoint"`
	Token         string                  `json:"token"`
	Session       string                  `json:"session_id"`
	Account       string                  `json:"account_jid"`
	Peers         []string                `json:"allowed_peers"`
}
type appCommand struct {
	ID         string `json:"id"`
	CallID     string `json:"call_id"`
	Op         string `json:"op"`
	ProviderID string `json:"provider_id"`
	Peer       string `json:"peer_jid"`
	Payload    struct {
		Media   string `json:"media"`
		SDP     string `json:"sdp_offer"`
		Consent bool   `json:"consent_confirmed"`
	} `json:"payload"`
	Cancelled bool `json:"cancelled"`
}
type appResult struct {
	ID         string `json:"id"`
	OK         bool   `json:"ok"`
	ProviderID string `json:"provider_id,omitempty"`
	SDP        string `json:"sdp_answer,omitempty"`
	Error      string `json:"error_code,omitempty"`
	NotStarted bool   `json:"not_started,omitempty"`
}
type appGateway struct {
	callHours             appCallHoursState
	providerDiagnostics   labDiagnostics
	groups                *managedGroups
	avatars               managedAvatars
	messages              *unified.Journal
	server                *server
	cfg                   appGatewayConfig
	boot                  string
	seq                   int64
	client                *http.Client
	mu                    sync.Mutex
	retired               []string
	uploading             atomic.Bool
	rejectingOutsideHours atomic.Bool
}

func newAppGateway(s *server, path string) (*appGateway, error) {
	if path == "" {
		return nil, nil
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, errors.New("gateway_config_unavailable")
	}
	var c appGatewayConfig
	if json.Unmarshal(raw, &c) != nil {
		return nil, errors.New("gateway_config_invalid")
	}
	u, err := url.Parse(c.Endpoint)
	if err != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || u.Path != "/api/platform/call-gateway" || len(c.Token) < 32 || len(c.Token) > 256 || (!c.Managed && (len(c.Peers) < 1 || len(c.Peers) > 5 || c.Session == "")) || s.recordings == nil || s.recordings.cfg.Account != c.Account || s.recordings.cfg.Managed != c.Managed {
		return nil, errors.New("gateway_config_invalid")
	}
	for _, peer := range c.Peers {
		found := false
		for _, p := range s.recordings.cfg.Peers {
			if p == peer {
				found = true
			}
		}
		if !found {
			return nil, errors.New("gateway_peer_not_recordable")
		}
	}
	_, err = s.sessions.store.db.Exec(`CREATE TABLE IF NOT EXISTS app_commands (id TEXT PRIMARY KEY, request TEXT NOT NULL, state TEXT NOT NULL, result BLOB)`)
	if err != nil {
		return nil, err
	}
	g := &appGateway{server: s, cfg: c, boot: randomUUID(), client: &http.Client{Timeout: 12 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return errors.New("gateway_redirect_denied") }}}
	if c.Messaging != nil {
		g.groups = &managedGroups{cache: make(map[string]groupCacheEntry), queue: make(chan types.JID, 64)}
		if !c.Managed || c.Messaging.Scope.Account != c.Account {
			return nil, unified.ErrConfiguration
		}
		g.messages, err = unified.New(context.Background(), s.sessions.store.db, c.Messaging.Scope, c.Messaging.Key)
		if err != nil {
			return nil, unified.ErrConfiguration
		}
		rows, err := s.sessions.store.db.Query("SELECT COALESCE(jid,'') FROM sessions")
		if err != nil {
			return nil, unified.ErrConfiguration
		}
		count := 0
		for rows.Next() {
			var raw string
			if rows.Scan(&raw) != nil {
				rows.Close()
				return nil, unified.ErrConfiguration
			}
			count++
			jid, parseErr := types.ParseJID(raw)
			if count > 1 || (raw != "" && (parseErr != nil || jid.ToNonAD().String() != c.Account)) {
				rows.Close()
				return nil, unified.ErrConfiguration
			}
		}
		err = rows.Err()
		rows.Close()
		if err != nil {
			return nil, unified.ErrConfiguration
		}
	}
	if c.Managed {
		if !s.runtimeExclusive {
			return nil, errors.New("runtime_fence_required")
		}
		if _, err = s.sessions.store.db.Exec(`CREATE TABLE IF NOT EXISTS app_runtime (boot_id TEXT PRIMARY KEY, opened_at INTEGER NOT NULL)`); err != nil {
			return nil, err
		}
		rows, e := s.sessions.store.db.Query(`SELECT boot_id FROM app_runtime ORDER BY opened_at DESC LIMIT 16`)
		if e != nil {
			return nil, e
		}
		for rows.Next() {
			var boot string
			if e = rows.Scan(&boot); e != nil {
				rows.Close()
				return nil, e
			}
			g.retired = append(g.retired, boot)
		}
		err = rows.Err()
		rows.Close()
		if err != nil {
			return nil, err
		}
		if _, err = s.sessions.store.db.Exec(`INSERT INTO app_runtime(boot_id,opened_at) VALUES(?,?)`, g.boot, time.Now().UnixMilli()); err != nil {
			return nil, err
		}
	}
	if err := g.initCallHours(); err != nil {
		return nil, err
	}
	return g, nil
}
func randomUUID() string {
	x := newSessionID()
	return x[:8] + "-" + x[8:12] + "-" + x[12:16] + "-" + x[16:20] + "-" + x[20:]
}
func (g *appGateway) allowed(peer string) bool {
	if g.cfg.Managed {
		return directPeer(peer)
	}
	for _, p := range g.cfg.Peers {
		if p == peer {
			return true
		}
	}
	return false
}
func (g *appGateway) request(ctx context.Context, path, mime string, data []byte) ([]byte, error) {
	now := time.Now()
	if !g.callsOpen(now) {
		return nil, errors.New("gateway_outside_work_hours")
	}
	// Bound in-flight call HTTP requests (including large recordings) by any
	// approaching close. Messaging uses its independent transport.
	for boundary := now.Truncate(time.Minute).Add(time.Minute); boundary.Sub(now) <= 90*time.Second; boundary = boundary.Add(time.Minute) {
		if !g.callsOpen(boundary) {
			var cancel context.CancelFunc
			ctx, cancel = context.WithDeadline(ctx, boundary)
			defer cancel()
			break
		}
	}
	req, err := http.NewRequestWithContext(ctx, "POST", g.cfg.Endpoint+path, bytes.NewReader(data))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+g.cfg.Token)
	req.Header.Set("Content-Type", mime)
	client := g.client
	if mime == "application/zip" {
		copyClient := *g.client
		copyClient.Timeout = 90 * time.Second
		client = &copyClient
	}
	response, err := client.Do(req)
	if err != nil {
		return nil, errors.New("gateway_unreachable")
	}
	defer response.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(response.Body, 150000))
	if err != nil || response.StatusCode != 200 {
		return nil, errors.New("gateway_request_rejected")
	}
	return raw, nil
}
func (g *appGateway) snapshot(sess *Session) map[string]any {
	active := []map[string]any{}
	ended := []map[string]any{}
	offerCallers := map[string]*callerIdentity{}
	g.server.broker.mu.RLock()
	for _, r := range g.server.broker.calls {
		if r.SessionID == g.cfg.Session && g.allowed(r.Peer) {
			offerCallers[r.CallID] = r.Caller
			state := string(r.Status)
			if r.Status == StatusStarting {
				state = "ringing"
			}
			item := map[string]any{"provider_id": r.CallID, "peer_jid": r.Peer, "state": state, "direction": r.Direction}
			if r.Status == StatusRinging && r.RemoteAnswered && r.Direction == "outbound" {
				item["remote_answered"] = true
			}
			if ac, ok := sess.reg.get(r.CallID); ok {
				item["diagnostics"] = ac.audioDiagnostic()
			}
			active = append(active, item)
		}
	}
	g.server.broker.mu.RUnlock()
	for _, r := range g.server.broker.historyRows(g.cfg.Session, 20) {
		if g.allowed(r.Peer) {
			offerCallers[r.CallID] = r.Caller
			item := map[string]any{"provider_id": r.CallID, "peer_jid": r.Peer, "state": "ended", "direction": r.Direction}
			if r.Diagnostic != nil {
				item["diagnostics"] = r.Diagnostic
			}
			ended = append(ended, item)
		}
	}
	info := sess.info()
	// Enrich after releasing the broker lock. Local identity lookup cannot hold
	// up media/provider callbacks, and the whole batch has a bounded deadline.
	identityCtx, identityCancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	for _, rows := range [][]map[string]any{active, ended} {
		for _, item := range rows {
			if g.cfg.Managed && sess.client.Store.ID != nil && sess.client.Store.ID.ToNonAD().String() == g.cfg.Account && item["direction"] == "inbound" {
				if proof := offerCallers[item["provider_id"].(string)]; proof != nil {
					item["caller"] = proof
				}
			}
			if item["direction"] == "inbound" && identityCtx.Err() == nil {
				if identity := g.caller(identityCtx, sess, item["peer_jid"].(string)); identity != nil {
					proof, _ := item["caller"].(*callerIdentity)
					if proof == nil || proof.Phone == identity.Phone && identity.Name != "" {
						item["caller"] = identity
					}
				}
			}
		}
	}
	identityCancel()
	g.seq++
	result := map[string]any{"boot_id": g.boot, "seq": g.seq, "connected": info.State == "open" && sess.transportReady() && sess.client.Store.ID != nil && sess.client.Store.ID.ToNonAD().String() == g.cfg.Account, "active": active, "ended": ended}
	if g.cfg.Managed {
		result["max_seconds"] = managedCallMaxSeconds
		result["closed_process_boots"] = append([]string{}, g.retired...)
	}
	return result
}

// The idle heartbeat keeps the same authenticated endpoint and v1 contract.
// The Worker has always treated absent call IDs as no update, not closure.
type appSyncResult struct {
	CallHours      *appCallHoursPolicy `json:"call_hours"`
	AckSeq         *int64              `json:"ack_seq"`
	Commands       []appCommand        `json:"commands"`
	RejectIncoming []string            `json:"reject_incoming"`
	Recordings     []struct {
		CallID     string `json:"call_id"`
		ProviderID string `json:"provider_id"`
		Saved      bool   `json:"saved"`
	} `json:"recordings"`
}

func (g *appGateway) run(ctx context.Context) {
	g.runSync(ctx, time.Second, 30*time.Second)
}

func (g *appGateway) runSync(ctx context.Context, pollInterval, repairInterval time.Duration) {
	if g == nil {
		return
	}
	lastOK := time.Now()
	var lastFullAck time.Time
	var lastIdleState []byte
	results := []appResult{}
	timer := time.NewTicker(pollInterval)
	defer timer.Stop()
	flushResults := false
	retentionRevision := int64(-2)
	var nextRetentionCheck time.Time
	for {
		flushing := flushResults
		flushResults = false
		if !flushing {
			select {
			case <-ctx.Done():
				return
			case <-timer.C:
			case <-g.server.broker.appSyncWake:
			}
		} else if ctx.Err() != nil {
			return
		}
		if g.cfg.Managed && g.cfg.Session == "" {
			infos := g.server.sessions.infos()
			if len(infos) == 1 {
				g.cfg.Session = infos[0].ID
			}
		}
		sess, ok := g.server.sessions.Get(g.cfg.Session)
		if !ok {
			lastIdleState = nil
			continue
		}
		now := time.Now()
		if !g.callsOpen(now) {
			// No call HTTP, even for control cleanup. Preserve results in
			// memory/journal, and recordings in the existing durable spool.
			// The process-retirement fence repairs old boots after restart.
			sess.closeCallsForSchedule(ctx, false)
			if revision := g.callHoursRevision(); retentionRevision != revision && !now.Before(nextRetentionCheck) {
				if g.deferQuietRecordings(now) {
					retentionRevision = revision
				} else {
					nextRetentionCheck = now.Add(time.Minute)
				}
			}
			lastIdleState = nil
			lastOK = now
			continue
		}
		retentionRevision = -2
		nextRetentionCheck = time.Time{}
		if boundary := now.Truncate(time.Minute).Add(time.Minute); boundary.Sub(now) <= 4*time.Second &&
			!g.callsOpen(boundary) && sess.reg.count() > 0 {
			// Best effort finish BEFORE closing. If capacity stalls us past the
			// boundary, local teardown below sends no provider request.
			closeCtx, cancel := context.WithDeadline(ctx, boundary)
			sess.closeCallsForSchedule(closeCtx, true)
			// EndCall dispatches best effort signaling under closeCtx.
			time.AfterFunc(time.Until(boundary), cancel)
		}
		snapshot := g.snapshot(sess)
		active := snapshot["active"].([]map[string]any)
		var idleState []byte
		// Marshal the state without the sequence number. A late caller identity
		// or terminal diagnostic is data too, so it triggers a full exchange.
		if len(active) == 0 && len(results) == 0 && sess.reg.count() == 0 {
			seq := snapshot["seq"]
			delete(snapshot, "seq")
			idleState, _ = json.Marshal(snapshot)
			snapshot["seq"] = seq
		}
		full := idleState == nil || !bytes.Equal(lastIdleState, idleState) || time.Since(lastFullAck) >= repairInterval
		if !full {
			snapshot["ended"] = []map[string]any{}
			delete(snapshot, "closed_process_boots")
		} else if g.cfg.Managed && len(active) == 0 && len(results) == 0 {
			if recoverable := g.pendingCallRecordingIDs(); len(recoverable) > 0 {
				snapshot["retained_recordings"] = recoverable
			}
		}
		snapshot["results"] = results
		snapshot["call_hours_revision"] = g.callHoursRevision()
		raw, err := json.Marshal(snapshot)
		if err != nil {
			lastIdleState = nil
			continue
		}
		response, err := g.request(ctx, "/sync", "application/json", raw)
		var envelope struct {
			Result *appSyncResult `json:"result"`
		}
		if err != nil || json.Unmarshal(response, &envelope) != nil || envelope.Result == nil ||
			len(envelope.Result.Commands) > 1 ||
			(envelope.Result.AckSeq != nil && *envelope.Result.AckSeq != g.seq) {
			// A lost reply might have committed. The next full snapshot repairs
			// state with a newer sequence and retries durable results safely.
			lastIdleState = nil
			if time.Since(lastOK) > 15*time.Second {
				sess.teardownAllCalls("gateway_sync_timeout")
			}
			continue
		}
		result := envelope.Result
		lastOK = time.Now()
		if result.AckSeq != nil && result.CallHours != nil {
			g.rememberCallHours(result.CallHours)
		}
		if g.callsOpen(time.Now()) && result.AckSeq != nil && len(result.RejectIncoming) > 0 &&
			len(result.RejectIncoming) <= 20 && g.rejectingOutsideHours.CompareAndSwap(false, true) {
			// A slow provider decline must not delay active calls, command
			// pickup, or the heartbeat. An unchanged ringing offer is still
			// reported each tick, so later replies can retry a failed decline.
			go func(ids []string) {
				defer g.rejectingOutsideHours.Store(false)
				g.rejectOutsideHours(ctx, sess, ids)
			}(result.RejectIncoming)
		}
		if full {
			lastIdleState = nil
			// Do not enter compact mode unless the Worker acknowledged this
			// exact full sequence. Old Workers can continue using full polling.
			if result.AckSeq != nil {
				lastFullAck = lastOK
				lastIdleState = idleState
			}
		} else if result.AckSeq == nil {
			lastIdleState = nil
		}
		results = []appResult{}
		for _, command := range result.Commands {
			if !g.callsOpen(time.Now()) {
				break
			}
			results = append(results, g.execute(ctx, sess, command))
		}
		// At most one extra sync per regular tick. Once a command is
		// executed, publish its result without another one-second wait.
		flushResults = !flushing && len(results) > 0
		if sess.reg.count() != 0 || len(result.Commands) != 0 {
			continue
		}
		for _, item := range result.Recordings {
			if item.Saved {
				g.acknowledgeRecording(item.ProviderID)
				continue
			}
			if !g.callsOpen(time.Now()) || !g.canUpload(item.ProviderID) {
				continue
			}
			if g.uploading.CompareAndSwap(false, true) {
				go g.uploadRecording(ctx, item.ProviderID, item.CallID)
			}
			break // upload cannot block control polling or termination
		}
	}
}
func (g *appGateway) bundle(provider string) ([]byte, error) {
	store := g.server.recordings
	var id string
	var encrypted []byte
	if err := store.db.QueryRow("SELECT id,encrypted FROM recordings WHERE session_id=? AND call_id=? AND state IN ('ready','incomplete') AND expires_at>?", g.cfg.Session, provider, time.Now().UnixMilli()).Scan(&id, &encrypted); err != nil {
		return nil, err
	}
	n := store.aead.NonceSize()
	if len(encrypted) <= n {
		return nil, errors.New("recording_unavailable")
	}
	return store.aead.Open(nil, encrypted[:n], encrypted[n:], []byte(id))
}
func (g *appGateway) execute(ctx context.Context, sess *Session, cmd appCommand) appResult {
	return g.executeOwned(ctx, sess, cmd, "app:"+cmd.CallID)
}

// Ownership is selected by the authenticated server entry point, never by a
// browser payload. The isolated lab reuses this same immutable command journal.
func (g *appGateway) executeOwned(ctx context.Context, sess *Session, cmd appCommand, owner string) appResult {
	g.mu.Lock()
	defer g.mu.Unlock()
	failed := appResult{ID: cmd.ID, Error: "scope_denied", NotStarted: cmd.Op == "start"}
	if len(cmd.ID) != 36 || len(cmd.CallID) != 36 || !g.allowed(cmd.Peer) || sess.client.Store.ID == nil || sess.client.Store.ID.ToNonAD().String() != g.cfg.Account {
		return failed
	}
	canonical := cmd
	canonical.Cancelled = false
	request, _ := json.Marshal(canonical)
	if owner != "app:"+cmd.CallID {
		request = append([]byte(owner+"\x00"), request...)
	}
	digest := sha256.Sum256(request)
	fingerprint := hex.EncodeToString(digest[:])
	var prior string
	var state string
	var result []byte
	err := g.server.sessions.store.db.QueryRow("SELECT request,state,result FROM app_commands WHERE id=?", cmd.ID).Scan(&prior, &state, &result)
	if err == nil {
		if prior != fingerprint {
			return failed
		}
		var saved appResult
		if state == "done" && json.Unmarshal(result, &saved) == nil {
			return saved
		}
		return appResult{ID: cmd.ID, Error: "command_uncertain"}
	}
	if _, err = g.server.sessions.store.db.Exec("INSERT INTO app_commands(id,request,state) VALUES(?,?,'executing')", cmd.ID, fingerprint); err != nil {
		return appResult{ID: cmd.ID, Error: "command_uncertain"}
	}
	out := g.performOwned(ctx, sess, cmd, owner)
	encoded, _ := json.Marshal(out)
	if _, err = g.server.sessions.store.db.Exec("UPDATE app_commands SET state='done',result=? WHERE id=? AND state='executing'", encoded, cmd.ID); err != nil {
		return appResult{ID: cmd.ID, Error: "command_uncertain", ProviderID: out.ProviderID}
	}
	return out
}
func (g *appGateway) perform(ctx context.Context, sess *Session, cmd appCommand) appResult {
	return g.performOwned(ctx, sess, cmd, "app:"+cmd.CallID)
}

func (g *appGateway) performOwned(ctx context.Context, sess *Session, cmd appCommand, owner string) appResult {
	out := appResult{ID: cmd.ID, ProviderID: cmd.ProviderID}
	if cmd.Cancelled && cmd.Op == "start" {
		out.Error = "call_ended"
		out.NotStarted = true
		return out
	}
	if cmd.Op == "end" || cmd.Op == "reject" || cmd.Cancelled {
		if cmd.ProviderID == "" {
			out.OK = true
			return out
		}
		rec, ok := g.server.broker.getCall(cmd.ProviderID)
		if !ok {
			out.OK = true
			return out
		}
		if rec.SessionID != sess.id || rec.Peer != cmd.Peer || (rec.Owner != nil && *rec.Owner != owner) {
			out.Error = "scope_denied"
			return out
		}
		if cmd.Op == "reject" {
			if ac, exists := sess.reg.get(cmd.ProviderID); exists {
				origin := "command_reject"
				ac.rejectOrigin.Store(&origin)
				if err := ac.cm.RejectCall(ctx, cmd.ProviderID, core.EndCallReasonDeclined); err != nil {
					out.Error = "call_reject_unconfirmed"
					return out
				}
			}
		} else {
			if ac, exists := sess.reg.get(cmd.ProviderID); exists {
				ac.markEnd("command_end")
			}
			sess.terminateCall(cmd.ProviderID, core.EndCallReasonUserEnded)
		}
		out.OK = true
		return out
	}
	validMedia := !g.cfg.Managed && strings.HasPrefix(cmd.Payload.SDP, "v=0") && len(cmd.Payload.SDP) <= 24000 || g.cfg.Managed && cmd.Payload.Media == "websocket"
	if (cmd.Op != "start" && cmd.Op != "accept") || !cmd.Payload.Consent || !validMedia {
		out.Error = "scope_denied"
		out.NotStarted = cmd.Op == "start"
		return out
	}
	if cmd.Op == "start" {
		peer, parseErr := types.ParseJID(cmd.Peer)
		resolveCtx, resolveCancel := context.WithTimeout(ctx, 5*time.Second)
		resolved := wa.NewSocket(sess.client).ResolveLIDForPN(resolveCtx, peer)
		resolveCancel()
		if parseErr != nil || !g.allowed(resolved.String()) {
			out.Error = "scope_denied"
			out.NotStarted = true
			return out
		}
		if sess.reg.count() != 0 {
			out.Error = "busy"
			out.NotStarted = true
			return out
		}
		id := signaling.GenerateCallID()
		cm := sess.createCall(id)
		if cm == nil {
			out.Error = "busy"
			out.NotStarted = true
			return out
		}
		out.ProviderID = id
		g.server.broker.upsertCall(CallRecord{SessionID: sess.id, CallID: id, Owner: &owner, Direction: "outbound", Peer: cmd.Peer, StartedAt: time.Now().UnixMilli(), Status: StatusStarting})
		ac, _ := sess.reg.get(id)
		h, err := g.server.recordings.begin(sess.id, id, g.cfg.Account, cmd.Peer)
		if err != nil || !sess.reg.attachRecording(id, ac, h) {
			if h != nil {
				h.finish(false)
			}
			sess.removeCall(id)
			g.server.broker.endCall(id, "recording_failed")
			out.Error = "recording_unavailable"
			return out
		}
		answer, err := g.makeBridge(sess, id, owner, cmd.Payload.SDP)
		if err != nil {
			sess.removeCall(id)
			g.server.broker.endCall(id, "bridge_failed")
			out.Error = "microphone_setup_failed"
			return out
		}
		start := func() error {
			callCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
			defer cancel()
			return cm.StartCall(callCtx, id, resolved, false)
		}
		if g.cfg.Managed {
			g.armManaged(sess, id, start)
			out.OK = true
			return out
		}
		err = start()
		if err != nil {
			ac.interrupted.Store(true)
			sess.terminateCall(id, core.EndCallReasonUserEnded)
			out.Error = "provider_start_failed"
			return out
		}
		out.OK = true
		out.SDP = answer
		return out
	}
	rec, ok := g.server.broker.getCall(cmd.ProviderID)
	if !ok || rec.SessionID != sess.id || rec.Peer != cmd.Peer || (rec.Owner != nil && *rec.Owner != owner) {
		out.Error = "call_ended"
		return out
	}
	if !g.server.broker.setOwner(cmd.ProviderID, owner) {
		out.Error = "busy"
		return out
	}
	answer, err := g.makeBridge(sess, cmd.ProviderID, owner, cmd.Payload.SDP)
	if err != nil {
		sess.terminateCall(cmd.ProviderID, core.EndCallReasonUserEnded)
		out.Error = "microphone_setup_failed"
		return out
	}
	if g.cfg.Managed {
		g.armManaged(sess, cmd.ProviderID, func() error { return g.acceptManagedProvider(sess, cmd.ProviderID, owner) })
		out.OK = true
		return out
	}
	if err = g.acceptProvider(sess, cmd.ProviderID, owner); err != nil {
		out.Error = "recording_unavailable"
		return out
	}
	out.OK = true
	out.SDP = answer
	return out
}

func (g *appGateway) acceptProvider(sess *Session, id, owner string) error {
	payload := []byte(`{"record":true,"consent_confirmed":true}`)
	req := httptest.NewRequest("POST", "/", bytes.NewReader(payload))
	acceptCtx, acceptCancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer acceptCancel()
	req = req.WithContext(acceptCtx)
	req.SetPathValue("id", id)
	req.Header.Set("X-Client-Id", owner)
	response := httptest.NewRecorder()
	g.server.doAccept(sess, response, req)
	if response.Code != 200 {
		return errors.New("provider_accept_failed")
	}
	return nil
}

// Command acknowledgement prepares the exact call. Starting the provider waits
// for browser PCM so initial audio never accumulates before the browser opens.
func (g *appGateway) armManaged(sess *Session, id string, start func() error) {
	ac, ok := sess.reg.get(id)
	if !ok {
		return
	}
	bridge := ac.bridge.Load()
	if bridge == nil || bridge.stream == nil {
		return
	}
	bridge.stream.setStart(func() error {
		g.mu.Lock()
		defer g.mu.Unlock()
		ac.launchMu.Lock()
		defer ac.launchMu.Unlock()
		select {
		case <-bridge.stream.done:
			return errors.New("call_closed")
		default:
		}
		current, exists := sess.reg.get(id)
		if !exists || current != ac || ac.bridge.Load() != bridge {
			return errors.New("call_closed")
		}
		return start()
	})
}

func (g *appGateway) acceptManagedProvider(sess *Session, id, owner string) error {
	ac, ok := sess.reg.get(id)
	if !ok {
		return errors.New("call_closed")
	}
	rec, ok := g.server.broker.getCall(id)
	if !ok || rec.SessionID != sess.id || rec.Owner == nil || *rec.Owner != owner {
		return errors.New("call_scope_changed")
	}
	h, err := g.server.recordings.begin(sess.id, id, g.cfg.Account, rec.Peer)
	if err != nil {
		return err
	}
	if !sess.reg.attachRecording(id, ac, h) {
		h.finish(false)
		return errors.New("call_closed")
	}
	rec.Recording = true
	g.server.broker.upsertCall(*rec)
	g.server.broker.emitIncomingClaimed(sess.id, id, owner)
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	return ac.cm.AcceptCall(ctx, id)
}
func (g *appGateway) makeBridge(sess *Session, id, owner, sdp string) (string, error) {
	if g.cfg.Managed {
		ac, ok := sess.reg.get(id)
		if !ok {
			return "", errors.New("call_ended")
		}
		ac.prepared.Store(true)
		ac.setupMu.Lock()
		defer ac.setupMu.Unlock()
		if ac.bridge.Load() != nil {
			return "", errors.New("call_bridge_exists")
		}
		bridge := newStreamBridge(func(pcm []float32) {
			if current, ok := sess.reg.get(id); ok && current == ac {
				ac.diagnostic.browser.add(time.Now())
				if h := ac.recording.Load(); h != nil {
					h.capture.Add(0, pcm, time.Now())
				}
				ac.cm.FeedCapturedPCM(pcm)
			}
		}, func() {
			go func() {
				g.mu.Lock()
				defer g.mu.Unlock()
				if current, ok := sess.reg.get(id); ok && current == ac {
					ac.markEnd("audio_transport")
					ac.interrupted.Store(true)
					sess.terminateCall(id, core.EndCallReasonUserEnded)
				}
			}()
		})
		bridge.stream.onDiagnosis = func(d streamEndDiagnostic) { sess.diag.lastStream.Store(&d); ac.diagnostic.stream.Store(&d) }
		sess.setBridge(id, bridge)
		return "", nil
	}
	raw, _ := json.Marshal(map[string]string{"sdp_offer": sdp})
	req := httptest.NewRequest("POST", "/", bytes.NewReader(raw))
	req.SetPathValue("id", id)
	req.Header.Set("X-Client-Id", owner)
	response := httptest.NewRecorder()
	g.server.doWebRTC(sess, response, req)
	var result struct {
		Answer string `json:"sdp_answer"`
	}
	if response.Code != 200 || json.Unmarshal(response.Body.Bytes(), &result) != nil || result.Answer == "" {
		return "", errors.New("bridge_setup_failed")
	}
	return result.Answer, nil
}

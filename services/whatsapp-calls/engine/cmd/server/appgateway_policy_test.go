package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"go.mau.fi/whatsmeow/types/events"
)

func closedPolicy(revision int64) *appCallHoursPolicy {
	days := make([]*appCallDay, 7)
	// Choose yesterday in UTC but avoid an overnight shift.
	days[(int(time.Now().UTC().Weekday())+5)%7] = &appCallDay{Start: "08:00", End: "09:00"}
	return &appCallHoursPolicy{Revision: revision, Schedule: &appCallWeek{Timezone: "UTC", Days: days}}
}

func TestCallHoursLocalCalendar(T *testing.T) {
	days := make([]*appCallDay, 7)
	days[0] = &appCallDay{Start: "22:00", End: "06:00"} // Monday in Baku
	p := &appCallHoursPolicy{Revision: 1, Schedule: &appCallWeek{Timezone: "Asia/Baku", Days: days}}
	location, ok := p.location()
	if !ok {
		T.Fatal("valid schedule rejected")
	}
	for _, check := range []struct {
		at   string
		open bool
	}{
		{"2026-12-14T17:59:59Z", false}, {"2026-12-14T18:00:00Z", true},
		{"2026-12-15T01:59:59Z", true}, {"2026-12-15T02:00:00Z", false},
	} {
		n, _ := time.Parse(time.RFC3339, check.at)
		if p.open(n, location) != check.open {
			T.Fatalf("calendar not enforced at %s", check.at)
		}
	}
}

func TestCallHoursColdRestartAndBrokerWakeEmitNoClosedRequests(t *testing.T) {
	g, sess := testGateway(t)
	g.rememberCallHours(closedPolicy(5))
	restarted := &appGateway{cfg: g.cfg, server: g.server, boot: randomUUID()}
	if err := restarted.initCallHours(); err != nil {
		t.Fatal(err)
	}
	if restarted.callHoursRevision() != 5 || restarted.callsOpen(time.Now()) {
		t.Fatal("restart lost the schedule")
	}
	sess.mgr.nativeGateway = restarted
	offer := &events.CallOffer{}
	offer.Timestamp = time.Now()
	sess.onIncomingOffer(context.Background(), offer)
	if sess.reg.count() != 0 || sess.diag.offers.Load() != 0 {
		t.Fatal("a late offer allocated a call")
	}
	requests := atomic.Int32{}
	syncs := make(chan struct{}, 16)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		var in testSyncPayload
		_ = json.NewDecoder(r.Body).Decode(&in)
		_ = json.NewEncoder(w).Encode(map[string]any{"result": map[string]any{"ack_seq": in.Seq}})
		select {
		case syncs <- struct{}{}:
		default:
		}
	}))
	defer srv.Close()
	restarted.cfg.Endpoint, restarted.client = srv.URL, srv.Client()
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	defer func() { cancel(); <-done }()
	go func() { defer close(done); restarted.runSync(ctx, 35*time.Millisecond, time.Hour) }()
	for n := 0; n < 5; n++ {
		g.server.broker.wakeAppSync()
		time.Sleep(25 * time.Millisecond)
	}
	if requests.Load() != 0 {
		t.Fatalf("closed policy emitted %d call requests", requests.Load())
	}
	restarted.rememberCallHours(&appCallHoursPolicy{Revision: 4})
	if restarted.callsOpen(time.Now()) {
		t.Fatal("old policy reopened the gate")
	}
	restarted.rememberCallHours(&appCallHoursPolicy{Revision: 6})
	select {
	case <-syncs:
	case <-time.After(time.Second):
		t.Fatal("no automatic reopening")
	}
}

func TestCallHoursStopsExistingCallLocallyAndDefersFinalHTTP(t *testing.T) {
	g, sess := testGateway(t)
	g.rememberCallHours(closedPolicy(1))
	owner := "operator"
	if sess.createCall("existing-call") == nil {
		t.Fatal("synthetic registration failed")
	}
	g.server.broker.upsertCall(CallRecord{SessionID: sess.id, CallID: "existing-call", Owner: &owner, Peer: g.cfg.Peers[0], Direction: "inbound", Status: StatusConnected})
	received := make(chan testSyncPayload, 64)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var payload testSyncPayload
		_ = json.NewDecoder(r.Body).Decode(&payload)
		_ = json.NewEncoder(w).Encode(map[string]any{"result": map[string]any{"ack_seq": payload.Seq}})
		received <- payload
	}))
	defer srv.Close()
	g.cfg.Endpoint, g.client = srv.URL, srv.Client()
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	defer func() { cancel(); <-done }()
	go func() { defer close(done); g.runSync(ctx, 50*time.Millisecond, time.Hour) }()
	select {
	case p := <-received:
		t.Fatalf("existing call caused an off-hours request: %+v", p)
	case <-time.After(250 * time.Millisecond):
	}
	if sess.reg.count() != 0 || len(g.server.broker.historyRows(sess.id, 20)) != 1 {
		t.Fatal("local media and terminal cleanup were not completed")
	}
	g.rememberCallHours(&appCallHoursPolicy{Revision: 2})
	select {
	case p := <-received:
		if len(p.Active) != 0 || len(p.Ended) != 1 || p.Ended[0]["provider_id"] != "existing-call" {
			t.Fatalf("reopen lost deferred terminal evidence: %+v", p)
		}
	case <-time.After(time.Second):
		t.Fatal("terminal synchronization did not resume")
	}
}

func TestManagedRecordingDefersOnlyUntilMondayWithCap(t *testing.T) {
	g, sess := testGateway(t)
	days := make([]*appCallDay, 7)
	days[0] = &appCallDay{Start: "09:00", End: "18:00"}
	days[4] = days[0]
	g.rememberCallHours(&appCallHoursPolicy{Revision: 1, Schedule: &appCallWeek{Timezone: "Asia/Baku", Days: days}})
	closed, _ := time.Parse(time.RFC3339, "2026-12-18T14:00:00Z")
	mondayRetry, _ := time.Parse(time.RFC3339, "2026-12-21T07:00:00Z")
	db := g.server.recordings.db
	insert := func(id, session, state string, created, expires time.Time) {
		t.Helper()
		if _, err := db.Exec(`INSERT INTO recordings(id,session_id,call_id,state,created_at,expires_at,encrypted)
		  VALUES(?,?,?, ?,?,?,?)`, id, session, id, state, created.UnixMilli(), expires.UnixMilli(), []byte{1}); err != nil {
			t.Fatal(err)
		}
	}
	baseline := closed.Add(24 * time.Hour)
	insert("deferred", sess.id, "ready", closed.Add(-time.Minute), baseline)
	insert("unrelated", "another-tenant-session", "ready", closed.Add(-time.Minute), baseline)
	insert("delivered", sess.id, "delivered", closed.Add(-time.Minute), baseline)
	old := closed.Add(-29 * 24 * time.Hour)
	insert("cap", sess.id, "incomplete", old, closed.Add(time.Hour))
	insert("expired", sess.id, "ready", old, closed.Add(-time.Minute))
	expires := func(id string) int64 {
		t.Helper()
		var ms int64
		if err := db.QueryRow("SELECT expires_at FROM recordings WHERE id=?", id).Scan(&ms); err != nil {
			t.Fatal(err)
		}
		return ms
	}
	if !g.deferQuietRecordings(closed) || expires("deferred") != baseline.UnixMilli() {
		t.Fatal("non-managed retention changed")
	}
	g.cfg.Managed = true
	g.server.recordings.cfg.Managed = true
	if !g.deferQuietRecordings(closed) {
		t.Fatal("scheduled retention failed")
	}
	if expires("deferred") != mondayRetry.UnixMilli() || expires("cap") != old.Add(30*24*time.Hour).UnixMilli() {
		t.Fatal("retention did not stop at reopening plus grace or archive cap")
	}
	if expires("unrelated") != baseline.UnixMilli() || expires("delivered") != baseline.UnixMilli() ||
		expires("expired") != closed.Add(-time.Minute).UnixMilli() {
		t.Fatal("unrelated, delivered, or expired recordings were extended")
	}
}

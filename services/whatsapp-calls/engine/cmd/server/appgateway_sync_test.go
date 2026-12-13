package main

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

type testSyncPayload struct {
	Seq     int64            `json:"seq"`
	Active  []map[string]any `json:"active"`
	Ended   []map[string]any `json:"ended"`
	Results []appResult      `json:"results"`
	Size    int              `json:"-"`
}

func TestGatewayRecoversCompactIdleSyncAndWakesForChanges(t *testing.T) {
	g, sess := testGateway(t)
	seed := CallRecord{SessionID: sess.id, CallID: "recent-call", Peer: g.cfg.Peers[0], Direction: "outbound", Status: StatusRinging}
	g.server.broker.upsertCall(seed)
	g.server.broker.endCall(seed.CallID, "test")

	received := make(chan testSyncPayload, 16)
	var counter atomic.Int32
	remote := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		var payload testSyncPayload
		raw, err := io.ReadAll(req.Body)
		if err != nil || json.Unmarshal(raw, &payload) != nil {
			t.Error("gateway sent invalid JSON")
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		payload.Size = len(raw)
		ack := payload.Seq
		switch counter.Add(1) {
		case 2:
			ack-- // First compact heartbeat gets an invalid acknowledgement.
		case 6:
			// Worker might already have applied the final event when the reply
			// is lost. The next request must carry the same terminal evidence.
			w.WriteHeader(http.StatusServiceUnavailable)
			received <- payload
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"result": map[string]any{"ack_seq": ack, "commands": []appCommand{}}})
		received <- payload
	}))
	defer remote.Close()
	g.cfg.Endpoint, g.client = remote.URL, remote.Client()
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	const tick = 900 * time.Millisecond
	defer func() { cancel(); <-done }()
	go func() { defer close(done); g.runSync(ctx, tick, time.Hour) }()
	next := func(wait time.Duration) testSyncPayload {
		t.Helper()
		select {
		case p := <-received:
			if p.Active == nil || p.Ended == nil || p.Results == nil {
				t.Fatalf("v1 arrays may not be omitted or null: %+v", p)
			}
			return p
		case <-time.After(wait):
			t.Fatal("gateway did not sync")
			return testSyncPayload{}
		}
	}
	first := next(3 * time.Second)
	short := next(3 * time.Second)
	repair := next(3 * time.Second)
	idle := next(3 * time.Second)
	if len(first.Ended) != 1 || len(short.Ended) != 0 || len(repair.Ended) != 1 || len(idle.Ended) != 0 {
		t.Fatalf("expected full, compact, full repair, compact; got %d %d %d %d", len(first.Ended), len(short.Ended), len(repair.Ended), len(idle.Ended))
	}
	if short.Size >= first.Size || short.Seq+1 != repair.Seq {
		t.Fatalf("expected compact heartbeat and a fresh repair sequence; got %+v %+v", short, repair)
	}
	incoming := CallRecord{SessionID: sess.id, CallID: "new-call", Peer: g.cfg.Peers[0], Direction: "inbound", Status: StatusRinging}
	g.server.broker.upsertCall(incoming)
	active := next(tick / 2)
	if len(active.Active) != 1 || active.Active[0]["provider_id"] != incoming.CallID {
		t.Fatalf("active call change did not reach Worker immediately: %+v", active)
	}
	g.server.broker.endCall(incoming.CallID, "test")
	final := next(tick / 2)
	if len(final.Active) != 0 || len(final.Ended) != 2 || final.Ended[0]["provider_id"] != incoming.CallID {
		t.Fatalf("terminal evidence was not sent immediately: %+v", final)
	}
	replayed := next(2 * tick)
	nextIdle := next(2 * tick)
	if len(replayed.Ended) != 2 || replayed.Ended[0]["provider_id"] != incoming.CallID ||
		replayed.Seq <= final.Seq || len(nextIdle.Ended) != 0 {
		t.Fatalf("terminal event loss must repair before compacting: %+v %+v", replayed, nextIdle)
	}
}

func TestGatewayProcessesCommandOnCompactHeartbeat(t *testing.T) {
	g, sess := testGateway(t)
	g.server.broker.upsertCall(CallRecord{SessionID: sess.id, CallID: "history", Peer: g.cfg.Peers[0], Direction: "outbound", Status: StatusRinging})
	g.server.broker.endCall("history", "test")
	cmd := cancelledCommand()
	received := make(chan testSyncPayload, 16)
	var commandIssued atomic.Bool
	remote := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		var payload testSyncPayload
		if json.NewDecoder(req.Body).Decode(&payload) != nil {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		commands := []appCommand{}
		if len(payload.Ended) == 0 && len(payload.Results) == 0 && commandIssued.CompareAndSwap(false, true) {
			commands = append(commands, cmd)
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"result": map[string]any{"ack_seq": payload.Seq, "commands": commands}})
		received <- payload
	}))
	defer remote.Close()
	g.cfg.Endpoint, g.client = remote.URL, remote.Client()
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	defer func() { cancel(); <-done }()
	go func() { defer close(done); g.runSync(ctx, time.Second, time.Hour) }()
	next := func(deadline time.Duration) testSyncPayload {
		t.Helper()
		select {
		case p := <-received:
			return p
		case <-time.After(deadline):
			t.Fatal("missing expected sync")
			return testSyncPayload{}
		}
	}
	full, short := next(2*time.Second), next(2*time.Second)
	if len(full.Ended) != 1 || len(short.Ended) != 0 {
		t.Fatalf("command must originate from compact heartbeat: %+v %+v", full, short)
	}
	flushed := next(800 * time.Millisecond)
	if len(flushed.Results) != 1 || flushed.Results[0].ID != cmd.ID ||
		!flushed.Results[0].NotStarted || len(flushed.Ended) != 1 {
		t.Fatalf("command result must be flushed without waiting for the poll: %+v", flushed)
	}
}

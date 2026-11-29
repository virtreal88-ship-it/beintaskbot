package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	waBinary "go.mau.fi/whatsmeow/binary"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	"google.golang.org/protobuf/proto"
	"wacalls/internal/unified"
)

func TestHostedProviderDiagnosticsNeverRetainContent(t *testing.T) {
	d := &labDiagnostics{}
	l := labProviderLogger{diagnostics: d}
	secret := "private-key transcript person@example.invalid 15550000001"
	l.Errorf(secret, secret)
	l.Warnf("Error decrypting message %s from %s: %v", secret, secret, errors.Join(unified.ErrConfiguration, errors.New(secret)))
	l.Sub(secret).Infof(secret, secret)
	var wg sync.WaitGroup
	for n := 0; n < 20; n++ {
		wg.Add(1)
		go func() { defer wg.Done(); l.Debugf("Decrypting message from %s", secret) }()
	}
	wg.Wait()
	values := d.snapshot()
	raw, _ := json.Marshal(values)
	if strings.Contains(string(raw), "private") || strings.Contains(string(raw), "155500") || values["provider_decrypt_started"] != 20 || values["provider_buffer_configuration_failed"] != 1 || values["provider_decrypt_failed"] != 1 {
		t.Fatal("diagnostic counters unsafe or incorrect")
	}
	values["provider_decrypt_started"] = 0
	if d.snapshot()["provider_decrypt_started"] != 20 {
		t.Fatal("snapshot aliases internal state")
	}
}

func TestHostedProviderDiagnosticsSourceIsolation(t *testing.T) {
	a := &appGateway{messages: &unified.Journal{}}
	b := &appGateway{messages: &unified.Journal{}}
	manager := &SessionManager{nativeGateway: a}
	logger := manager.providerLogger()
	logger.Sub("Recv").Debugf("%s", &waBinary.Node{Tag: "message", Attrs: waBinary.Attrs{"id": "secret"}})
	a.observeProviderEvent(&events.Message{})
	a.observeProviderEvent(&events.UndecryptableMessage{})
	a.observeProviderEvent(&events.Connected{})
	got := a.providerDiagnostics.snapshot()
	if got["provider_frame_message"] != 1 || got["event_message"] != 1 || got["event_undecryptable"] != 1 || got["event_connected"] != 1 {
		t.Fatal(got)
	}
	if len(b.providerDiagnostics.snapshot()) != 0 {
		t.Fatal("source counters leaked")
	}
}

// Exercise the logger created for the managed source and the real journal.
func TestHostedSenderPhoneCaptureReadsReceiveFrameOnly(t *testing.T) {
	for _, module := range []string{"Recv", "Send"} {
		t.Run(module, func(t *testing.T) {
			ctx := context.Background()
			db, err := openDB(filepath.Join(t.TempDir(), "capture.db"))
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { db.Close() })
			scope := unified.Scope{Tenant: "test-tenant", Source: "test-source", Account: "12025550100@s.whatsapp.net", Generation: "test-1"}
			journal, err := unified.New(ctx, db, scope, bytes.Repeat([]byte{5}, 32))
			if err != nil {
				t.Fatal(err)
			}
			gateway := &appGateway{messages: journal}
			manager := &SessionManager{nativeGateway: gateway}
			chat := types.NewJID("120363000000001", types.GroupServer)
			lid := types.NewJID("123456789012345", types.HiddenUserServer)
			phone := types.NewJID("12025550101", types.DefaultUserServer)
			const id = "SYNTHETIC_GROUP_EVENT"
			frame := &waBinary.Node{Tag: "message", Attrs: waBinary.Attrs{
				"from": chat, "participant": lid, "participant_pn": phone, "id": id, "t": "1782135600",
			}}
			manager.providerLogger().Sub(module).Debugf("%s", frame)
			event := &events.Message{Info: types.MessageInfo{
				MessageSource: types.MessageSource{Chat: chat, Sender: lid, IsGroup: true},
				ID:            id, Timestamp: time.Unix(1782135600, 0),
			}, Message: &waE2E.Message{Conversation: proto.String("Synthetic message")}}
			if !journal.Capture(ctx, event, nil) {
				t.Fatal("message capture failed")
			}
			rows, err := journal.Events(ctx, 0, 2)
			if err != nil || len(rows) != 1 {
				t.Fatalf("stored rows = %d, error = %v", len(rows), err)
			}
			var envelope unified.Envelope
			if err := json.Unmarshal(rows[0].Payload, &envelope); err != nil {
				t.Fatal(err)
			}
			var want string
			if module == "Recv" {
				want = phone.String()
			}
			if envelope.SenderAlt != want {
				t.Fatalf("stored SenderAlt = %q, want %q", envelope.SenderAlt, want)
			}
			raw, _ := json.Marshal(gateway.providerDiagnostics.snapshot())
			if strings.Contains(string(raw), phone.User) || strings.Contains(string(raw), id) {
				t.Fatal("diagnostic snapshot exposed sender evidence")
			}
		})
	}
}

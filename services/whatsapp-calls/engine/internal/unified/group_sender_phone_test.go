package unified

import (
	"context"
	"encoding/json"
	"path/filepath"
	"strconv"
	"testing"
	"time"

	waBinary "go.mau.fi/whatsmeow/binary"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	"google.golang.org/protobuf/proto"
)

func TestCaptureGroupSenderPhoneFromSameFrame(t *testing.T) {
	chat := types.NewJID("120363000000001", types.GroupServer)
	lid := types.NewJID("123456789012345", types.HiddenUserServer)
	phone := types.NewJID("12025550101", types.DefaultUserServer)
	otherPhone := types.NewJID("12025550102", types.DefaultUserServer)
	stamp := time.Unix(1782135600, 0)
	const providerID = "SYNTHETIC_GROUP_EVENT"

	tests := []struct {
		name      string
		attrs     func(waBinary.Attrs)
		event     func(*events.Message)
		conflicts bool
		want      types.JID
	}{
		{name: "missing addressing mode", want: phone},
		{name: "empty addressing mode", attrs: func(a waBinary.Attrs) { a["addressing_mode"] = "" }, want: phone},
		{name: "regular lid mode keeps parsed alternate",
			attrs: func(a waBinary.Attrs) { a["addressing_mode"] = "lid" },
			event: func(e *events.Message) { e.Info.AddressingMode, e.Info.SenderAlt = "lid", phone }, want: phone},
		{name: "explicit conflicting mode",
			attrs: func(a waBinary.Attrs) { a["addressing_mode"] = "pn" },
			event: func(e *events.Message) { e.Info.AddressingMode = "pn" }},
		{name: "unknown explicit mode", attrs: func(a waBinary.Attrs) { a["addressing_mode"] = "other" }},
		{name: "LID alone", attrs: func(a waBinary.Attrs) { delete(a, "participant_pn") }},
		{name: "alternate is a LID", attrs: func(a waBinary.Attrs) { a["participant_pn"] = lid }},
		{name: "malformed phone", attrs: func(a waBinary.Attrs) {
			a["participant_pn"] = types.NewJID("02025550101", types.DefaultUserServer)
		}},
		{name: "matching redundant lid",
			attrs: func(a waBinary.Attrs) { a["participant_lid"] = lid },
			event: func(e *events.Message) { e.Info.SenderAlt = lid }, want: phone},
		{name: "conflicting lid", attrs: func(a waBinary.Attrs) {
			a["participant_lid"] = types.NewJID("223456789012345", types.HiddenUserServer)
		}},
		{name: "two phone numbers for the same frame key", conflicts: true},
		{name: "another group", event: func(e *events.Message) { e.Info.Chat = types.NewJID("120363000000002", types.GroupServer) }},
		{name: "another participant", event: func(e *events.Message) { e.Info.Sender = types.NewJID("223456789012345", types.HiddenUserServer) }},
		{name: "another event", event: func(e *events.Message) { e.Info.ID = "SYNTHETIC_OTHER_EVENT" }},
		{name: "another timestamp", event: func(e *events.Message) { e.Info.Timestamp = stamp.Add(time.Second) }},
		{name: "outgoing echo", event: func(e *events.Message) { e.Info.IsFromMe = true }},
		{name: "existing alternate", event: func(e *events.Message) { e.Info.SenderAlt = otherPhone }, want: otherPhone},
		{name: "private message",
			attrs: func(a waBinary.Attrs) { a["from"] = lid },
			event: func(e *events.Message) { e.Info.Chat, e.Info.IsGroup = lid, false }},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			j := journal(t, database(t, filepath.Join(t.TempDir(), "journal.db")), testScope)
			attrs := waBinary.Attrs{"from": chat, "participant": lid, "participant_pn": phone,
				"id": providerID, "t": strconv.FormatInt(stamp.Unix(), 10)}
			if tt.attrs != nil {
				tt.attrs(attrs)
			}
			noteFrame := func() {
				packed, err := waBinary.Marshal(waBinary.Node{Tag: "message", Attrs: attrs})
				if err != nil {
					t.Fatal(err)
				}
				unpacked, err := waBinary.Unpack(packed)
				if err != nil {
					t.Fatal(err)
				}
				node, err := waBinary.Unmarshal(unpacked)
				if err != nil {
					t.Fatal(err)
				}
				j.ObserveGroupSenderFrame(node)
			}
			noteFrame()
			if tt.conflicts {
				attrs["participant_pn"] = otherPhone
				noteFrame()
			}
			event := &events.Message{Info: types.MessageInfo{
				MessageSource: types.MessageSource{Chat: chat, Sender: lid, IsGroup: true}, ID: providerID, Timestamp: stamp,
			}, Message: &waE2E.Message{Conversation: proto.String("Synthetic message")}}
			if tt.event != nil {
				tt.event(event)
			}
			original := event.Info.SenderAlt
			ctx := context.Background()
			if !j.Capture(ctx, event, nil) || !j.Capture(ctx, event, nil) {
				t.Fatal("message capture failed")
			}
			rows, err := j.Events(ctx, 0, 2)
			if err != nil || len(rows) != 1 {
				t.Fatalf("stored rows = %d, error = %v", len(rows), err)
			}
			var envelope Envelope
			if err := json.Unmarshal(rows[0].Payload, &envelope); err != nil {
				t.Fatal(err)
			}
			if envelope.Sender != event.Info.Sender.String() || envelope.SenderAlt != tt.want.String() {
				t.Fatalf("stored SenderAlt = %q, want %q", envelope.SenderAlt, tt.want)
			}
			if event.Info.SenderAlt != original {
				t.Fatal("capture changed the provider event")
			}
		})
	}
}

func TestGroupSenderPhoneEvidenceExpires(t *testing.T) {
	chat := types.NewJID("120363000000001", types.GroupServer)
	lid := types.NewJID("123456789012345", types.HiddenUserServer)
	phone := types.NewJID("12025550101", types.DefaultUserServer)
	stamp := time.Unix(1782135600, 0)
	info := types.MessageInfo{MessageSource: types.MessageSource{Chat: chat, Sender: lid, IsGroup: true},
		ID: "SYNTHETIC_GROUP_EVENT", Timestamp: stamp}
	key := groupSenderFrameKey{chat: chat, sender: lid, id: info.ID, timestamp: stamp.Unix()}
	var frames groupSenderFrames

	frames.observe(key, phone, stamp)
	if got := frames.take(info, stamp.Add(groupSenderFrameTTL)); !got.IsEmpty() {
		t.Fatal("expired evidence supplied a number")
	}
}

package unified

import (
	"context"
	"encoding/json"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/types/events"
)

// Capture acknowledges protocol messages only after the encrypted journal commit.
func (j *Journal) Capture(ctx context.Context, raw any, client *whatsmeow.Client) bool {
	switch event := raw.(type) {
	case *events.Message:
		key, envelope, retain, err := MessageEnvelope(event)
		if err != nil {
			return false
		}
		if !retain {
			return true
		}
		if envelope.Variant == "" && envelope.MessageType != "unsupported" &&
			!envelope.FromMe && event.Info.IsGroup && event.Info.AddressingMode == "" &&
			event.Info.Edit == "" && (event.Info.SenderAlt.IsEmpty() ||
			event.Info.SenderAlt.ToNonAD() == event.Info.Sender.ToNonAD()) {
			if phone := j.groupSenderFrames.take(event.Info, time.Now()); !phone.IsEmpty() {
				envelope.SenderAlt = phone.String()
			}
		}
		if !envelope.FromMe && envelope.Variant == "control" && client != nil {
			attachIncomingReaction(ctx, &envelope, event, client.Store)
			attachIncomingTextEdit(ctx, &envelope, event, client)
		}
		payload, err := json.Marshal(envelope)
		if err != nil {
			return false
		}
		_, err = j.Append(ctx, key, payload)
		return err == nil
	case *events.Receipt:
		for _, id := range event.MessageIDs {
			envelope := Envelope{Kind: "receipt", Chat: event.Chat.ToNonAD().String(), Sender: event.Sender.ToNonAD().String(), ProviderID: id,
				FromMe: event.IsFromMe, Timestamp: event.Timestamp.UnixMilli(), Status: string(event.Type)}
			key, _ := json.Marshal([]any{"receipt", event.Chat.String(), event.Sender.String(), id, envelope.Status, envelope.Timestamp})
			payload, err := json.Marshal(envelope)
			if err != nil {
				return false
			}
			if _, err = j.Append(ctx, string(key), payload); err != nil {
				return false
			}
		}
	}
	return true
}

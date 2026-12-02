package unified

import (
	"context"
	"encoding/json"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/store"
	"go.mau.fi/whatsmeow/types"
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
			!event.Info.IsGroup && event.Info.Edit == "" && client != nil && client.Store != nil {
			fillDirectAlternate(ctx, &envelope, client.Store.LIDs)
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

// Fill a missing address from the paired account's verified two-way mapping.
// Keep the physical chat, sender and journal key unchanged.
func fillDirectAlternate(ctx context.Context, envelope *Envelope, lids store.LIDStore) {
	if lids == nil {
		return
	}
	alternate := &envelope.RecipientAlt
	if !envelope.FromMe {
		if envelope.Sender != envelope.Chat {
			return
		}
		alternate = &envelope.SenderAlt
	}
	if *alternate != "" {
		return
	}
	chat, err := types.ParseJID(envelope.Chat)
	if err != nil {
		return
	}
	var counterpart types.JID
	switch chat.Server {
	case types.HiddenUserServer:
		counterpart, err = lids.GetPNForLID(ctx, chat)
	case types.DefaultUserServer:
		counterpart, err = lids.GetLIDForPN(ctx, chat)
	default:
		return
	}
	if err == nil && !counterpart.IsEmpty() && quoteChatMatches(ctx, *envelope, counterpart.String(), lids) {
		*alternate = counterpart.String()
	}
}

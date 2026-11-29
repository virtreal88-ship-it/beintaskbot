package unified

import (
	"regexp"
	"sync"
	"time"

	waBinary "go.mau.fi/whatsmeow/binary"
	"go.mau.fi/whatsmeow/types"
)

const (
	groupSenderFrameLimit = 256
	groupSenderFrameTTL   = 2 * time.Minute
)

var groupSenderPhoneUser = regexp.MustCompile(`^[1-9][0-9]{7,14}$`)

type groupSenderFrameKey struct {
	chat, sender types.JID
	id           string
	timestamp    int64
}

type groupSenderFrame struct {
	phone   types.JID
	expires time.Time
}

type groupSenderFrames struct {
	mu      sync.Mutex
	pending map[groupSenderFrameKey]groupSenderFrame
}

// ObserveGroupSenderFrame receives the authenticated node before whatsmeow
// parses it. The journal is bound to one source. Only the address from this
// frame can supply the number for the corresponding message event for two minutes.
func (j *Journal) ObserveGroupSenderFrame(node *waBinary.Node) {
	if node == nil || node.Tag != "message" {
		return
	}
	attrs := node.AttrGetter()
	chat := attrs.JID("from")
	if !attrs.OK() || chat.Server != types.GroupServer || chat.User == "" {
		return
	}
	key := groupSenderFrameKey{
		chat: chat, sender: attrs.JID("participant"),
		id: attrs.String("id"), timestamp: attrs.UnixTime("t").Unix(),
	}
	if !attrs.OK() || key.sender.Server != types.HiddenUserServer || key.sender.User == "" ||
		!validProviderID(key.id) || key.timestamp <= 0 {
		return
	}
	phone, _ := node.Attrs["participant_pn"].(types.JID)
	mode := node.Attrs["addressing_mode"]
	alternateLID := node.Attrs["participant_lid"]
	if jid, ok := alternateLID.(types.JID); ok && jid.ToNonAD() == key.sender.ToNonAD() {
		alternateLID = nil
	}
	edit := node.Attrs["edit"]
	if (mode != nil && mode != "") || (alternateLID != nil && alternateLID != "") ||
		(edit != nil && edit != "") ||
		phone.Server != types.DefaultUserServer || !groupSenderPhoneUser.MatchString(phone.User) {
		phone = types.EmptyJID
	}
	j.groupSenderFrames.observe(key, phone.ToNonAD(), time.Now())
}

func (frames *groupSenderFrames) observe(key groupSenderFrameKey, phone types.JID, now time.Time) {
	frames.mu.Lock()
	defer frames.mu.Unlock()

	if prior, ok := frames.pending[key]; ok && now.Before(prior.expires) {
		if phone != prior.phone {
			prior.phone = types.EmptyJID
			frames.pending[key] = prior
		}
		return
	}
	if phone.IsEmpty() {
		return
	}
	for id, frame := range frames.pending {
		if !now.Before(frame.expires) {
			delete(frames.pending, id)
		}
	}
	if len(frames.pending) >= groupSenderFrameLimit {
		return
	}
	if frames.pending == nil {
		frames.pending = make(map[groupSenderFrameKey]groupSenderFrame)
	}
	frames.pending[key] = groupSenderFrame{phone: phone, expires: now.Add(groupSenderFrameTTL)}
}

func (frames *groupSenderFrames) take(info types.MessageInfo, now time.Time) types.JID {
	key := groupSenderFrameKey{chat: info.Chat, sender: info.Sender, id: info.ID, timestamp: info.Timestamp.Unix()}
	frames.mu.Lock()
	defer frames.mu.Unlock()

	frame := frames.pending[key]
	delete(frames.pending, key)
	if !now.Before(frame.expires) {
		return types.EmptyJID
	}
	return frame.phone
}

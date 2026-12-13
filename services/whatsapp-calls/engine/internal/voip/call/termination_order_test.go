package call

import (
	"context"
	waBinary "go.mau.fi/whatsmeow/binary"
	"go.mau.fi/whatsmeow/types"
	"log/slog"
	"testing"
	"time"
	"wacalls/internal/voip/core"
	"wacalls/internal/voip/media"
)

// No WhatsApp client or network. Only the terminal signaling method is needed.
type terminalSocket struct{ core.VoipSocket }

func (terminalSocket) Query(context.Context, waBinary.Node) (*waBinary.Node, error) { return nil, nil }
func (terminalSocket) RejectIncomingCall(context.Context, types.JID, types.JID, string) error {
	return nil
}

func TestEndedCallbackFollowsLocalMediaCleanup(t *testing.T) {
	for _, mode := range []string{"local", "reject", "remote"} {
		t.Run(mode, func(t *testing.T) {
			m := NewCallManager(terminalSocket{}, slog.Default())
			m.currentCall = NewIncomingCall("test-call", "12345@lid", "12345@lid", "", core.CallMediaTypeAudio)
			stop := make(chan struct{})
			m.keepaliveStop = stop
			m.rtpSession = media.NewWhatsAppOpusSession(123)
			callbacks := 0
			m.OnEnded = func(c *CallInfo) {
				callbacks++
				if !c.IsEnded() || m.rtpSession != nil || m.keepaliveStop != nil {
					t.Error("ended before media cleanup")
				}
				select {
				case <-stop:
				default:
					t.Error("keepalive still running")
				}
			}
			switch mode {
			case "local":
				if e := m.EndCall(context.Background(), core.EndCallReasonUserEnded); e != nil {
					t.Fatal(e)
				}
			case "reject":
				if e := m.RejectCall(context.Background(), "test-call", core.EndCallReasonDeclined); e != nil {
					t.Fatal(e)
				}
			case "remote":
				m.HandleCallTerminate(&waBinary.Node{Tag: "call", Content: []waBinary.Node{{Tag: "terminate", Attrs: waBinary.Attrs{"call-id": "test-call"}}}})
			}
			if callbacks != 1 {
				t.Fatal("missing terminal confirmation")
			}
		})
	}
}

type silentHoursSocket struct {
	terminalSocket
	queried chan struct{}
}

func (s silentHoursSocket) Query(context.Context, waBinary.Node) (*waBinary.Node, error) {
	select {
	case s.queried <- struct{}{}:
	default:
	}
	return nil, nil
}

func TestClosedHoursLocalEndDoesNotSignalProvider(t *testing.T) {
	sock := silentHoursSocket{queried: make(chan struct{}, 1)}
	m := NewCallManager(sock, slog.Default())
	m.currentCall = NewIncomingCall("test-call", "12345@lid", "12345@lid", "", core.CallMediaTypeAudio)
	ended := false
	m.OnEnded = func(c *CallInfo) { ended = c.IsEnded() }
	if err := m.EndCallLocally(core.EndCallReasonUserEnded); err != nil || !ended {
		t.Fatalf("local end failed: %v", err)
	}
	select {
	case <-sock.queried:
		t.Fatal("silent shutdown sent a provider query")
	case <-time.After(25 * time.Millisecond):
	}
}

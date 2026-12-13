package main

import (
	"context"
	"time"

	"wacalls/internal/voip/core"
)

func canRejectOutsideHours(rec *CallRecord, sessionID string) bool {
	return rec != nil && rec.SessionID == sessionID && rec.Direction == "inbound" &&
		rec.Status == StatusRinging && rec.Owner == nil
}

// The CRM supplies exact provider IDs in an acknowledged response, never an
// instruction to tear down a session. Recheck active state before signaling
// the provider; connected calls and already owned offers are outside this path.
func (g *appGateway) rejectOutsideHours(ctx context.Context, sess *Session, ids []string) {
	if len(ids) > 20 {
		return
	}
	for _, id := range ids {
		rec, ok := g.server.broker.getCall(id)
		if !ok || !canRejectOutsideHours(rec, sess.id) {
			continue
		}
		ac, live := sess.reg.get(id)
		if !live {
			continue
		}
		origin := "outside_work_hours"
		if !ac.rejectOrigin.CompareAndSwap(nil, &origin) {
			continue
		}
		rejectCtx, cancel := context.WithTimeout(ctx, time.Second)
		err := ac.cm.RejectCall(rejectCtx, id, core.EndCallReasonDeclined)
		cancel()
		if err != nil {
			ac.rejectOrigin.CompareAndSwap(&origin, nil)
		}
	}
}

package main

import "testing"

func TestOutsideHoursRejectionIsScopedToUnownedInboundOffer(t *testing.T) {
	owner := "pending-operator"
	for _, tc := range []struct {
		name string
		call CallRecord
		want bool
	}{
		{"incoming", CallRecord{SessionID: "a", Direction: "inbound", Status: StatusRinging}, true},
		{"other-session", CallRecord{SessionID: "b", Direction: "inbound", Status: StatusRinging}, false},
		{"outbound", CallRecord{SessionID: "a", Direction: "outbound", Status: StatusRinging}, false},
		{"already-connected", CallRecord{SessionID: "a", Direction: "inbound", Status: StatusConnected}, false},
		{"already-owned", CallRecord{SessionID: "a", Direction: "inbound", Status: StatusRinging, Owner: &owner}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := canRejectOutsideHours(&tc.call, "a"); got != tc.want {
				t.Fatalf("canRejectOutsideHours = %t; want %t", got, tc.want)
			}
		})
	}
}

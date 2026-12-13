package main

import (
	"context"
	"encoding/json"
	"io"
	"os"
	"regexp"
	"strconv"
	"sync"
	"time"
	// The runtime image and host can differ; use reproducible IANA rules.
	_ "time/tzdata"
)

type appCallDay struct {
	Start string `json:"start"`
	End   string `json:"end"`
}

type appCallWeek struct {
	Timezone string        `json:"timezone"`
	Days     []*appCallDay `json:"days"`
}

type appCallHoursPolicy struct {
	Revision int64        `json:"revision"`
	Schedule *appCallWeek `json:"schedule"`
	Invalid  bool         `json:"invalid"`
}

type appCallHoursState struct {
	mu       sync.Mutex
	policy   *appCallHoursPolicy
	location *time.Location
	checked  time.Time
}

var callClock = regexp.MustCompile(`^(?:[01][0-9]|2[0-3]):[0-5][0-9]$`)

func (p *appCallHoursPolicy) location() (*time.Location, bool) {
	if p == nil || p.Revision < 0 || p.Revision >= 1<<53 {
		return nil, false
	}
	if p.Invalid {
		return nil, p.Schedule == nil
	}
	if p.Schedule == nil {
		return nil, true
	}
	s := p.Schedule
	if len(s.Days) != 7 || len(s.Timezone) < 1 || len(s.Timezone) > 80 {
		return nil, false
	}
	hasWorkingDay := false
	for _, day := range s.Days {
		if day == nil {
			continue
		}
		hasWorkingDay = true
		if !callClock.MatchString(day.Start) || !callClock.MatchString(day.End) || day.Start == day.End {
			return nil, false
		}
	}
	zone, err := time.LoadLocation(s.Timezone)
	return zone, err == nil && hasWorkingDay
}

func clockMinutes(value string) int {
	h, _ := strconv.Atoi(value[:2])
	m, _ := strconv.Atoi(value[3:])
	return h*60 + m
}

func (p *appCallHoursPolicy) open(now time.Time, location *time.Location) bool {
	if p == nil {
		// One discovery sync is necessary for legacy sources with no seed.
		return true
	}
	if p.Invalid {
		return false
	}
	if p.Schedule == nil {
		return true
	}
	now = now.In(location)
	day := (int(now.Weekday()) + 6) % 7
	minute := now.Hour()*60 + now.Minute()
	if today := p.Schedule.Days[day]; today != nil {
		start, end := clockMinutes(today.Start), clockMinutes(today.End)
		if start <= minute && (end <= start || minute < end) {
			return true
		}
	}
	if yesterday := p.Schedule.Days[(day+6)%7]; yesterday != nil {
		start, end := clockMinutes(yesterday.Start), clockMinutes(yesterday.End)
		return end <= start && minute < end
	}
	return false
}

func (g *appGateway) initCallHours() error {
	db := g.server.sessions.store.db
	if _, err := db.Exec(`CREATE TABLE IF NOT EXISTS app_call_hours (id INTEGER PRIMARY KEY CHECK (id=1), policy BLOB NOT NULL)`); err != nil {
		return err
	}
	var payload []byte
	if err := db.QueryRow(`SELECT policy FROM app_call_hours WHERE id=1`).Scan(&payload); err == nil {
		var policy appCallHoursPolicy
		if json.Unmarshal(payload, &policy) != nil {
			// A malformed call-policy cache cannot take down messaging.
			g.callHours.policy = &appCallHoursPolicy{Revision: -1, Invalid: true}
			return nil
		}
		zone, ok := policy.location()
		if ok {
			g.callHours.policy, g.callHours.location = &policy, zone
		} else {
			g.callHours.policy = &appCallHoursPolicy{Revision: -1, Invalid: true}
		}
	}
	return nil
}

// The SQLite cache belongs to the same scoped gateway as the device. Full
// process restart therefore does not cause a closed-hours probe. A Worker
// response or explicit supervisor policy update can advance, never roll back,
// its revision. No call endpoint is queried to check a local minute boundary.
func (g *appGateway) rememberCallHours(policy *appCallHoursPolicy) {
	g.callHours.mu.Lock()
	defer g.callHours.mu.Unlock()
	g.rememberCallHoursLocked(policy)
}

func (g *appGateway) rememberCallHoursLocked(policy *appCallHoursPolicy) {
	if old := g.callHours.policy; old != nil && policy.Revision <= old.Revision {
		return
	}
	zone, valid := policy.location()
	if !valid {
		return
	}
	payload, err := json.Marshal(policy)
	if err != nil {
		return
	}
	g.callHours.policy, g.callHours.location = policy, zone
	// In-memory protection remains active even if the volume goes read-only.
	// Last successful on-disk policy is preserved for process restarts.
	_, _ = g.server.sessions.store.db.Exec(`INSERT INTO app_call_hours(id,policy) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET policy=excluded.policy`, payload)
}

func (g *appGateway) callsOpen(now time.Time) bool {
	g.callHours.mu.Lock()
	defer g.callHours.mu.Unlock()
	// An owner save can wake the engine while it makes no CRM requests.
	// Check only a local file in the scope of this engine's supervisor.
	if g.cfg.CallHoursPath != "" && time.Since(g.callHours.checked) >= 200*time.Millisecond {
		g.callHours.checked = time.Now()
		if file, err := os.Open(g.cfg.CallHoursPath); err == nil {
			var policy appCallHoursPolicy
			if raw, err := io.ReadAll(io.LimitReader(file, 32769)); err == nil && len(raw) <= 32768 && json.Unmarshal(raw, &policy) == nil {
				g.rememberCallHoursLocked(&policy)
			}
			_ = file.Close()
		}
	}
	return g.callHours.policy.open(now, g.callHours.location)
}

func (g *appGateway) callHoursRevision() int64 {
	g.callHours.mu.Lock()
	defer g.callHours.mu.Unlock()
	if g.callHours.policy == nil {
		return -1
	}
	return g.callHours.policy.Revision
}

// Only managed recordings actually waiting when configured hours close may
// stay on the encrypted spool until reopening plus a small upload window.
// Unrelated sources/lab recordings keep their original 24-hour expiry.
func (g *appGateway) deferQuietRecordings(now time.Time) bool {
	if !g.cfg.Managed || g.server.recordings == nil || !g.server.recordings.cfg.Managed {
		return true
	}
	g.callHours.mu.Lock()
	p, zone := g.callHours.policy, g.callHours.location
	g.callHours.mu.Unlock()
	if p == nil || p.Invalid || p.Schedule == nil || p.open(now, zone) {
		return true
	}
	var resume time.Time
	for candidate := now.Truncate(time.Minute).Add(time.Minute); candidate.Sub(now) <= 7*24*time.Hour; candidate = candidate.Add(time.Minute) {
		if p.open(candidate, zone) {
			resume = candidate
			break
		}
	}
	if resume.IsZero() {
		return true
	}
	keepUntil := resume.Add(2 * time.Hour).UnixMilli()
	archiveLifetime := int64((30 * 24 * time.Hour) / time.Millisecond)
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	_, err := g.server.recordings.db.ExecContext(ctx, `UPDATE recordings
	  SET expires_at=MIN(?,created_at+?)
	  WHERE session_id=? AND state IN ('ready','incomplete') AND encrypted IS NOT NULL
	    AND expires_at>? AND expires_at<MIN(?,created_at+?)`, keepUntil, archiveLifetime, g.cfg.Session, now.UnixMilli(), keepUntil, archiveLifetime)
	return err == nil
}

func (g *appGateway) appliesCallHours(sess *Session) bool {
	return g.cfg.Managed || sess.id == g.cfg.Session
}

package entity

import (
	"errors"
	"time"
)

var (
	ErrGoalRequired    = errors.New("current goal required")
	ErrTrialUsed       = errors.New("trial already started")
	ErrLessonConflict  = errors.New("conflicting lesson")
	ErrInvalidSchedule = errors.New("invalid trial schedule")
)

type LessonID string

type Schedule struct {
	StartsAt        time.Time
	Timezone        string
	DurationMinutes int32
}

type Trial struct {
	ID LessonID
	Schedule
	Status string
}

func (s Schedule) Reminders(now time.Time) []time.Time {
	var times []time.Time
	for _, lead := range []time.Duration{24 * time.Hour, 5 * time.Minute} {
		if at := s.StartsAt.Add(-lead); at.After(now) {
			times = append(times, at)
		}
	}
	return times
}

package entity

import (
	"errors"
	"time"
)

type TurnID int64
type JobID int64
type Kind string

const (
	BatchQuietPeriod      = 2 * time.Second
	MaxBatchDuration      = 8 * time.Second
	Start            Kind = "start"
	Batch            Kind = "batch"
)

type Turn struct {
	ID        TurnID
	JobID     JobID
	RequestID string
	Kind      Kind
	OpenedAt  time.Time
	DueAt     time.Time
}

type TurnPlan struct {
	Kind     Kind
	OpenedAt time.Time
	Extend   TurnID
	DueAt    time.Time
}

// PlanBatch opens a new batch unless the latest turn can still accept messages.
func PlanBatch(previous *Turn, now time.Time) TurnPlan {
	due := now.Add(BatchQuietPeriod)
	if previous == nil || previous.Kind != Batch || !now.Before(previous.DueAt) {
		return TurnPlan{Kind: Batch, OpenedAt: now, DueAt: due}
	}
	limit := previous.OpenedAt.Add(MaxBatchDuration)
	if due.After(limit) {
		due = limit
	}
	return TurnPlan{Kind: Batch, OpenedAt: previous.OpenedAt, Extend: previous.ID, DueAt: due}
}

func (kind Kind) ValidateSources(messages []Message) error {
	switch {
	case kind == Start && len(messages) == 1 && messages[0].Text == "/start":
		return nil
	case kind == Batch && len(messages) > 0:
		for _, m := range messages {
			if m.Text == "" || m.Text == "/start" {
				return errors.New("invalid batch source")
			}
		}
		return nil
	default:
		return errors.New("invalid turn sources")
	}
}

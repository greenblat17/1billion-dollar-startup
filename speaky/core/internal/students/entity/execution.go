package entity

import (
	"errors"
	"time"
)

var (
	ErrForbidden = errors.New("execution is not authorized")
	ErrConflict  = errors.New("operation payload changed")
)

type OperationID string
type ExecutionID string
type Execution struct {
	ID       ExecutionID
	Epoch    int64
	Deadline time.Time
}

func (current Execution) Authorizes(grant Execution, now time.Time) bool {
	return current == grant && current.Deadline.After(now)
}

type Action string

const (
	Register Action = "register"
	Renew    Action = "renew"
	Release  Action = "release"
)

type ExecutionCommand struct {
	StudentID   StudentID
	OperationID OperationID
	Action      Action
	Execution   Execution
}

func (current Execution) Next(cmd ExecutionCommand, now time.Time) (Execution, error) {
	next := cmd.Execution
	same := next.Epoch == current.Epoch && next.ID == current.ID
	switch cmd.Action {
	case Register:
		if next.Epoch > current.Epoch && next.Deadline.After(now) {
			return next, nil
		}
	case Renew:
		if same && current.Deadline.After(now) && next.Deadline.After(current.Deadline) {
			return next, nil
		}
	case Release:
		if next.Epoch < current.Epoch {
			return current, nil
		}
		if same || next.Epoch > current.Epoch {
			next.Deadline = time.Unix(0, 0).UTC()
			return next, nil
		}
	}
	return Execution{}, ErrForbidden
}

package handlers

import (
	"context"
	"errors"
	"fmt"
	"regexp"
)

type intakeError struct{ cause error }

var sqlStateFormat = regexp.MustCompile(`^[A-Z0-9]{5}$`)

func (e *intakeError) Error() string {
	var database interface{ SQLState() string }
	switch {
	case errors.Is(e.cause, context.Canceled):
		return "telegram intake canceled"
	case errors.Is(e.cause, context.DeadlineExceeded):
		return "telegram intake deadline exceeded"
	case errors.As(e.cause, &database):
		if state := database.SQLState(); sqlStateFormat.MatchString(state) {
			return "telegram intake failed: SQLSTATE " + state
		}
	}
	return fmt.Sprintf("telegram intake failed (%T)", e.cause)
}

func (e *intakeError) Is(target error) bool { return errors.Is(e.cause, target) }

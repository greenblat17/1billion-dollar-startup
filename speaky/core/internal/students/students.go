package students

import (
	"context"
	"database/sql"
	"errors"
	"fmt"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/internal/studentdb"
)

type StudentID string

type Store struct {
	DB *sql.DB
}

// VerifiedUserID comes from authenticated ingress, independently of the claimed sender.
type TelegramUpdate struct {
	VerifiedUserID int64
	SenderID       int64
	IsStart        bool
}

var ErrNotFound = errors.New("student not found")

var ErrUntrustedIdentity = errors.New("unverified or mismatched Telegram identity")

func (s Store) ResolveStudent(ctx context.Context, update TelegramUpdate) (StudentID, error) {
	userID := update.VerifiedUserID
	if userID <= 0 || userID != update.SenderID {
		return "", ErrUntrustedIdentity
	}
	if !update.IsStart {
		id, err := findStudent(ctx, studentdb.New(s.DB), userID)
		return StudentID(id), err
	}

	tx, err := s.DB.BeginTx(ctx, &sql.TxOptions{Isolation: sql.LevelReadCommitted})
	if err != nil {
		return "", fmt.Errorf("begin registration: %w", err)
	}
	defer func() { _ = tx.Rollback() }()

	q := studentdb.New(tx)
	if err := q.CreateIfAbsent(ctx, userID); err != nil {
		return "", fmt.Errorf("register student: %w", err)
	}
	// A separate statement sees the winner of a concurrent insert under READ COMMITTED.
	id, err := findStudent(ctx, q, userID)
	if err != nil {
		return "", fmt.Errorf("find registered student: %w", err)
	}
	if err := tx.Commit(); err != nil {
		return "", fmt.Errorf("commit registration: %w", err)
	}
	return StudentID(id), nil
}

func findStudent(ctx context.Context, q *studentdb.Queries, userID int64) (string, error) {
	id, err := q.FindStudent(ctx, userID)
	if errors.Is(err, sql.ErrNoRows) {
		return "", ErrNotFound
	}
	return id, err
}

type Context struct {
	StudentID   StudentID
	CurrentCEFR *string
	Goal        *Goal
}

type Goal struct {
	GoalID       string
	CategoryID   string
	OriginalText string
}

func (s Store) Context(ctx context.Context, id StudentID) (Context, error) {
	row, err := studentdb.New(s.DB).ReadContext(ctx, string(id))
	if errors.Is(err, sql.ErrNoRows) {
		return Context{}, ErrNotFound
	}
	if err != nil {
		return Context{}, fmt.Errorf("read student context: %w", err)
	}
	result := Context{StudentID: StudentID(row.ID)}
	if row.CurrentCefr.Valid {
		result.CurrentCEFR = &row.CurrentCefr.String
	}
	if row.GoalID.Valid {
		result.Goal = &Goal{
			GoalID:       row.GoalID.String,
			CategoryID:   row.CategoryID.String,
			OriginalText: row.OriginalText.String,
		}
	}
	return result, nil
}

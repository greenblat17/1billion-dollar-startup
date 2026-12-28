package integration_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/platform/db"
)

func TestTransactionManagerRollsBackNestedRegistration(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	pool := database(t, nil)
	observer := database(t, nil)
	students := studentService(pool)
	update := start()
	abort := errors.New("abort after registration")
	err := db.NewTransactionManager(pool).WithinTransaction(ctx, func(ctx context.Context) error {
		id, err := students.ResolveStudent(ctx, update)
		if err != nil {
			return err
		}
		lookup := update
		lookup.IsStart = false
		found, err := students.ResolveStudent(ctx, lookup)
		if err != nil {
			return err
		}
		if id == "" || found != id {
			t.Fatal("nested registration was not visible inside the transaction")
		}
		if db.Transaction(ctx, observer) != nil {
			t.Fatal("a different pool reused the transaction")
		}
		checkRegistration(t, observer, update.SenderID, "")
		return abort
	})
	if !errors.Is(err, abort) {
		t.Fatalf("expected outer error, got %v", err)
	}
	checkRegistration(t, observer, update.SenderID, "")
}

func TestStudentLockRequiresTransaction(t *testing.T) {
	pool := database(t, nil)
	svc := studentService(pool)
	id := resolve(t, svc, start())
	if _, err := svc.LockForTurn(t.Context(), id); err == nil {
		t.Fatal("student lock succeeded outside a transaction")
	}
}

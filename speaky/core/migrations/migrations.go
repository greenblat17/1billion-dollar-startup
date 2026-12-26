package migrations

import (
	"context"
	"database/sql"
	"embed"
	"errors"
	"fmt"

	"github.com/pressly/goose/v3"
	"github.com/pressly/goose/v3/lock"
)

const (
	versionTable    = "public.goose_db_version"
	requiredVersion = 2
)

//go:embed *.sql
var files embed.FS

func Up(ctx context.Context, db *sql.DB) error {
	locker, err := lock.NewPostgresSessionLocker()
	if err != nil {
		return fmt.Errorf("configure migration lock: %w", err)
	}
	provider, err := goose.NewProvider(goose.DialectPostgres, db, files,
		goose.WithTableName(versionTable),
		goose.WithSessionLocker(locker),
		goose.WithVerbose(true),
	)
	if err != nil {
		return fmt.Errorf("configure Core migrations: %w", err)
	}
	if _, err := provider.Up(ctx); err != nil {
		return fmt.Errorf("apply Core migrations: %w", err)
	}
	return nil
}

func CheckReady(ctx context.Context, db *sql.DB) error {
	const query = `
		SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'core')
			AND COALESCE((
				SELECT is_applied FROM ` + versionTable + `
				WHERE version_id = $1 ORDER BY id DESC LIMIT 1
			), false)
	`
	var applied bool
	if err := db.QueryRowContext(ctx, query, requiredVersion).Scan(&applied); err != nil {
		return err
	}
	if !applied {
		return errors.New("required Core migration is pending")
	}
	return nil
}

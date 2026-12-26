package tg05

import (
	"context"
	"crypto/rand"
	"fmt"
	"net/url"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/riverqueue/river"
	"github.com/riverqueue/river/riverdriver/riverpgxv5"
	"github.com/riverqueue/river/rivermigrate"
	"github.com/stretchr/testify/require"
	"github.com/testcontainers/testcontainers-go"
	"github.com/testcontainers/testcontainers-go/wait"
)

const image = "pgvector/pgvector:0.8.1-pg17"
const transition = 60 * time.Second

type cluster struct {
	admin *pgxpool.Pool
	core  url.URL
}

func postgres(t *testing.T) cluster {
	ctx, cancel := context.WithTimeout(t.Context(), 2*time.Minute)
	defer cancel()
	password := rand.Text()
	db, err := testcontainers.Run(ctx, image,
		testcontainers.WithEnv(map[string]string{"POSTGRES_PASSWORD": password}),
		testcontainers.WithExposedPorts("5432/tcp"),
		testcontainers.WithWaitStrategy(wait.ForLog("database system is ready to accept connections").WithOccurrence(2)))
	testcontainers.CleanupContainer(t, db)
	require.NoError(t, err)
	addr, err := db.PortEndpoint(ctx, "5432/tcp", "")
	require.NoError(t, err)
	dsn := url.URL{Scheme: "postgres", User: url.UserPassword("postgres", password), Host: addr, Path: "postgres", RawQuery: "sslmode=disable"}
	admin, err := pgxpool.New(ctx, dsn.String())
	require.NoError(t, err)
	t.Cleanup(admin.Close)
	var version string
	require.NoError(t, admin.QueryRow(ctx, "show server_version").Scan(&version))
	require.True(t, strings.HasPrefix(version, "17."))
	t.Logf("go=%s image=%s server=%s", runtime.Version(), image, version)
	rolePassword := rand.Text()
	_, err = admin.Exec(ctx, "create role core login password '"+rolePassword+"'")
	require.NoError(t, err)
	dsn.User = url.UserPassword("core", rolePassword)
	dsn.RawQuery = "sslmode=disable&search_path=core,public"
	return cluster{admin, dsn}
}

type fixture struct {
	db     *pgxpool.Pool
	client *river.Client[pgx.Tx]
}

func (c cluster) fresh(t *testing.T, index int) fixture {
	ctx, cancel := context.WithTimeout(t.Context(), transition)
	defer cancel()
	name := fmt.Sprintf("scenario%d", index)
	_, err := c.admin.Exec(ctx, "create database "+name)
	require.NoError(t, err)
	_, err = c.admin.Exec(ctx, "grant create on database "+name+" to core")
	require.NoError(t, err)
	c.core.Path = name
	db, err := pgxpool.New(ctx, c.core.String())
	require.NoError(t, err)
	t.Cleanup(db.Close)
	_, err = db.Exec(ctx, "create schema core")
	require.NoError(t, err)
	var dbName, role, schema string
	require.NoError(t, db.QueryRow(ctx, "select current_database(), current_user, current_schema()").Scan(&dbName, &role, &schema))
	require.Equal(t, []string{name, "core", "core"}, []string{dbName, role, schema})
	driver := riverpgxv5.New(db)
	migrator, err := rivermigrate.New(driver, nil)
	require.NoError(t, err)
	result, err := migrator.Migrate(ctx, rivermigrate.DirectionUp, nil)
	require.NoError(t, err)
	t.Logf("database=%s role=%s schema=%s migrations=%d", name, role, schema, len(result.Versions))
	_, err = db.Exec(ctx, setup)
	require.NoError(t, err)
	client, err := river.NewClient(driver, &river.Config{MaxAttempts: 3})
	require.NoError(t, err)
	return fixture{db, client}
}

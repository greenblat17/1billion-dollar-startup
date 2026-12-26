// Check the Core source imports, including files behind build tags.
package main

import (
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
)

const internal = "internal/"

func within(path, root string) bool { return path == root || strings.HasPrefix(path, root+"/") }

func forbidden(pkg, dep string, direct bool) string {
	if within(dep, "cmd") {
		return "CORE-CMD: move shared code out of cmd"
	}
	domain, rest, local := strings.Cut(strings.TrimPrefix(pkg, internal), "/")
	handler := local && within(rest, "handlers")
	target := strings.TrimPrefix(dep, internal)
	owner, tail, _ := strings.Cut(target, "/")
	if direct && strings.HasPrefix(dep, internal) && within(tail, "internal") && !within(pkg, internal+owner) {
		return "CORE-PRIVATE: use the owning module's public operations"
	}
	if within(pkg, "internal/platform") {
		if strings.HasPrefix(dep, internal) && owner != "platform" {
			return "CORE-PLATFORM: inject a callback or move domain code to its adapter"
		}
		return ""
	}
	if !strings.HasPrefix(pkg, internal) || domain == "studentapi" {
		return ""
	}
	if handler {
		if within(dep, "database/sql") || within(dep, "github.com/jackc/pgx") || within(dep, "github.com/lib/pq") || within(tail, "internal/studentdb") {
			return "CORE-HANDLER-DB: call the domain operation instead of accessing SQL"
		}
	} else if within(dep, "net/http") || within(dep, "github.com/go-chi/chi") || within(tail, "handlers") || within(dep, "internal/studentapi") {
		return "CORE-TRANSPORT: move HTTP dependencies to the module's handlers"
	}
	return ""
}

var sql = regexp.MustCompile(`(?i)^\s*(select\s+|insert\s+into\s+|update\s+\S+\s+set\s+|delete\s+from\s+|with\s+\S+\s+as\s*\()`)

type edge struct{ pkg, file, dep string }

func main() {
	graph := map[string][]edge{}
	var imports []edge
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "expected Core module path")
		os.Exit(1)
	}
	module := os.Args[1] + "/"
	failed := false
	err := filepath.WalkDir(".", func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() || !strings.HasSuffix(path, ".go") {
			return nil
		}
		pkg := filepath.ToSlash(filepath.Dir(path))
		file, err := parser.ParseFile(token.NewFileSet(), path, nil, 0)
		if err != nil {
			return err
		}
		for _, imp := range file.Imports {
			name, _ := strconv.Unquote(imp.Path.Value)
			e := edge{pkg, path, strings.TrimPrefix(name, module)}
			imports = append(imports, e)
			if !strings.HasSuffix(path, "_test.go") {
				graph[pkg] = append(graph[pkg], e)
			}
		}
		ast.Inspect(file, func(n ast.Node) bool {
			switch node := n.(type) {
			case *ast.BasicLit:
				if node.Kind == token.STRING && strings.Contains("/"+pkg+"/", "/handlers/") {
					value, _ := strconv.Unquote(node.Value)
					if sql.MatchString(value) {
						fmt.Println(path, "CORE-HANDLER-SQL: move SQL into domain queries")
						failed = true
					}
				}
			case *ast.FuncDecl:
				if pkg != "internal/students/handlers" && pkg != "internal/studentapi" && node.Recv != nil && node.Name.Name == "GetStudentContext" && !strings.HasSuffix(path, "_test.go") {
					fmt.Println(path, "CORE-ADAPTER: implement GetStudentContext in students/handlers")
					failed = true
				}
			}
			return true
		})
		return nil
	})
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	for _, item := range imports {
		seen := map[string]bool{}
		var check func(edge, string)
		check = func(e edge, chain string) {
			if seen[e.dep] {
				return
			}
			seen[e.dep] = true
			chain += " -> " + e.dep
			if problem := forbidden(item.pkg, e.dep, e == item); problem != "" {
				fmt.Println(chain, problem)
				failed = true
				return
			}
			// Domain operations encapsulate SQL. Handlers may call those operations.
			if within(item.pkg, "internal/platform") || !strings.HasPrefix(item.pkg, internal) || strings.Contains(item.pkg+"/", "/handlers/") {
				return
			}
			if strings.HasPrefix(e.dep, internal) {
				for _, next := range graph[e.dep] {
					check(next, chain)
				}
			}
		}
		check(item, item.file)
	}
	if failed {
		os.Exit(1)
	}
}

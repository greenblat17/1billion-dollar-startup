// Check the Core source imports, including files behind build tags.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"go/ast"
	"go/importer"
	"go/parser"
	"go/token"
	"go/types"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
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
	client := local && within(rest, "clients")
	target := strings.TrimPrefix(dep, internal)
	owner, tail, _ := strings.Cut(target, "/")
	if within(pkg, "cmd") && strings.HasPrefix(dep, internal) && !within(dep, "internal/app") {
		return "CORE-ENTRY: assemble dependencies in internal/app"
	}
	if direct && strings.HasPrefix(dep, internal) && (within(tail, "internal") || within(tail, "repository/generated")) && !within(pkg, internal+owner) {
		return "CORE-PRIVATE: use the owning module's public operations"
	}
	if direct && within(tail, "repository/generated") && !within(pkg, internal+owner+"/repository") {
		return "CORE-PRIVATE: use the repository instead of generated queries"
	}
	if within(pkg, "internal/platform") {
		if strings.HasPrefix(dep, internal) && owner != "platform" {
			return "CORE-PLATFORM: inject a callback or move domain code to its adapter"
		}
		return ""
	}
	if !strings.HasPrefix(pkg, internal) || domain == "studentapi" || domain == "app" {
		return ""
	}
	driver := within(dep, "database/sql") || within(dep, "github.com/jackc/pgx") || within(dep, "github.com/lib/pq")
	if within(dep, "internal/app") {
		return "CORE-LAYER: application assembly imports modules, never the reverse"
	}
	if within(rest, "entity") && strings.HasPrefix(dep, internal) && !within(dep, pkg) {
		return "CORE-LAYER: keep entities independent"
	}
	if within(rest, "repository") && within(tail, "service") {
		return "CORE-LAYER: keep services out of repositories"
	}
	if handler {
		if driver || within(tail, "repository") {
			return "CORE-HANDLER-DB: call the domain operation instead of accessing SQL"
		}
	} else if !within(rest, "repository") && (driver || within(tail, "repository")) {
		return "CORE-LAYER: inject the repository through the service interface"
	} else if within(dep, "github.com/go-chi/chi") || within(tail, "handlers") || within(dep, "internal/studentapi") {
		return "CORE-TRANSPORT: keep inbound HTTP in handlers"
	} else if !client && (within(dep, "net/http") || within(tail, "clients")) {
		return "CORE-TRANSPORT: keep HTTP in handlers or clients and inject clients through interfaces"
	}
	return ""
}

// Use the compiler's export data so aliases, method values and cross-file
// declarations resolve to the actual SQL method, regardless of query text.
func checkTransportSQL(dirs []string) error {
	if len(dirs) == 0 {
		return nil
	}
	args := []string{"list", "-mod=readonly", "-deps", "-export", "-json=ImportPath,Export,Dir,GoFiles,DepOnly"}
	cmd := exec.Command("go", append(args, dirs...)...)
	cmd.Stderr = os.Stderr
	out, err := cmd.Output()
	if err != nil {
		return err
	}
	type pkg struct {
		ImportPath, Export, Dir string
		GoFiles                 []string
		DepOnly                 bool
	}
	var packages []pkg
	exports := map[string]string{}
	dec := json.NewDecoder(bytes.NewReader(out))
	for dec.More() {
		var p pkg
		if err := dec.Decode(&p); err != nil {
			return err
		}
		exports[p.ImportPath] = p.Export
		if !p.DepOnly {
			packages = append(packages, p)
		}
	}
	fs := token.NewFileSet()
	cfg := types.Config{Importer: importer.ForCompiler(fs, "gc", func(path string) (io.ReadCloser, error) {
		return os.Open(exports[path])
	})}
	for _, p := range packages {
		var files []*ast.File
		for _, name := range p.GoFiles {
			file, err := parser.ParseFile(fs, filepath.Join(p.Dir, name), nil, parser.SkipObjectResolution)
			if err != nil {
				return err
			}
			files = append(files, file)
		}
		info := types.Info{Selections: make(map[*ast.SelectorExpr]*types.Selection)}
		if _, err := cfg.Check(p.ImportPath, fs, files, &info); err != nil {
			return err
		}
		for expr, sel := range info.Selections {
			obj := sel.Obj()
			if obj.Pkg() == nil || sel.Kind() == types.FieldVal {
				continue
			}
			path := obj.Pkg().Path()
			if path == "database/sql" || within(path, "github.com/jackc/pgx") || within(path, "github.com/lib/pq") {
				return fmt.Errorf("%s CORE-HANDLER-SQL: call a domain operation instead of %s.%s", fs.Position(expr.Pos()), path, obj.Name())
			}
		}
	}
	return nil
}

type edge struct{ pkg, file, dep string }

func main() {
	graph := map[string][]edge{}
	var imports []edge
	var transportDirs []string
	importsOnly := len(os.Args) == 3 && os.Args[2] == "--imports-only"
	if len(os.Args) != 2 && !importsOnly {
		fmt.Fprintln(os.Stderr, "expected Core module path")
		os.Exit(1)
	}
	module := os.Args[1] + "/"
	failed := false
	err := filepath.WalkDir(".", func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() && (d.Name() == "handlers" || d.Name() == "clients") {
			transportDirs = append(transportDirs, "./"+filepath.ToSlash(path)+"/...")
		}
		if d.IsDir() || !strings.HasSuffix(path, ".go") {
			return nil
		}
		pkg := filepath.ToSlash(filepath.Dir(path))
		file, err := parser.ParseFile(token.NewFileSet(), path, nil, 0)
		if err != nil {
			return err
		}
		if within(pkg, "cmd") {
			if d.Name() != "main.go" || file.Name.Name != "main" {
				fmt.Println(path, "CORE-ENTRY: keep only main.go in cmd; move tests and assembly to internal/app")
				failed = true
			}
			for _, decl := range file.Decls {
				if g, ok := decl.(*ast.GenDecl); ok && g.Tok == token.IMPORT {
					continue
				}
				if fn, ok := decl.(*ast.FuncDecl); ok && fn.Name.Name == "main" && fn.Recv == nil {
					continue
				}
				fmt.Println(path, "CORE-ENTRY: move application declarations to internal/app")
				failed = true
			}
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
			if within(item.pkg, "internal/platform") || within(item.pkg, "internal/app") || !strings.HasPrefix(item.pkg, internal) || strings.Contains(item.pkg+"/", "/handlers/") {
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
	if !importsOnly {
		if err := checkTransportSQL(transportDirs); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
	}
}

package contract_test

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"strings"
	"testing"

	"github.com/getkin/kin-openapi/openapi3"
	"github.com/getkin/kin-openapi/openapi3filter"
	"github.com/getkin/kin-openapi/routers"
	"github.com/getkin/kin-openapi/routers/gorillamux"
)

type fixture struct {
	Name     string
	Method   string
	Path     string
	Headers  map[string]string
	Body     json.RawMessage
	Status   int
	Response json.RawMessage
	Invalid  string
}

func TestTextContract(t *testing.T) {
	checkContract(t, "text")
}

func TestVoiceContract(t *testing.T) {
	checkContract(t, "voice")
}

func checkContract(t *testing.T, channel string) {
	services := map[string]routers.Router{}
	for _, service := range []string{"agent", "core"} {
		dir := service
		if service == "core" {
			dir = "core/api"
		}
		doc, err := openapi3.NewLoader().LoadFromFile("../../../" + dir + "/openapi/" + channel + "-v1.yaml")
		if err != nil {
			t.Fatal(err)
		}
		if doc.OpenAPI != "3.0.3" {
			t.Fatalf("%s: expected OpenAPI 3.0.3, got %s", service, doc.OpenAPI)
		}
		if err := doc.Validate(t.Context(), openapi3.EnableSchemaFormatValidation()); err != nil {
			t.Fatalf("%s: %v", service, err)
		}
		services[service], err = gorillamux.NewRouter(doc)
		if err != nil {
			t.Fatal(err)
		}
	}

	data, err := os.ReadFile("../../" + channel + "/cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []fixture
	if err := json.Unmarshal(data, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) == 0 {
		t.Fatal("empty fixture set")
	}
	for _, c := range cases {
		t.Run(c.Name, func(t *testing.T) {
			service, _, _ := strings.Cut(strings.TrimPrefix(c.Path, "/internal/"), "/")
			if strings.HasPrefix(c.Path, "/v1/lessons/") {
				service = "core"
			}
			router := services[service]
			if router == nil {
				t.Fatalf("unknown service for %s", c.Path)
			}
			req, err := http.NewRequest(c.Method, "https://"+service+c.Path, bytes.NewReader(c.Body))
			if err != nil {
				t.Fatal(err)
			}
			if c.Body != nil {
				req.Header.Set("Content-Type", "application/json")
			}
			for name, value := range c.Headers {
				req.Header.Set(name, value)
			}
			route, params, err := router.FindRoute(req)
			if err != nil {
				t.Fatalf("%s %s: %v", c.Method, c.Path, err)
			}
			if student, ok := params["student_id"]; ok {
				foreign := c.Name == "foreign-context" || c.Name == "foreign-replay"
				if (student != req.Header.Get("X-Student-ID")) != foreign || (foreign && c.Status != http.StatusForbidden) {
					t.Fatal("student ownership mismatch")
				}
			}
			c.validate(t, req, route, params)
		})
	}
}

func (c fixture) validate(t *testing.T, req *http.Request, route *routers.Route, params map[string]string) {
	bearer := map[string]string{"agent": "Bearer test-core-to-agent", "core": "Bearer test-agent-to-core"}
	unauthenticated := errors.New("invalid service credential")
	checked := false
	options := &openapi3filter.Options{
		IncludeResponseStatus:             true,
		RejectWhenRequestBodyNotSpecified: true,
		SkipSettingDefaults:               true,
		AuthenticationFunc: func(_ context.Context, input *openapi3filter.AuthenticationInput) error {
			if strings.HasPrefix(req.URL.Path, "/v1/lessons/") {
				scheme := input.SecurityScheme
				if scheme.Type != "apiKey" || scheme.In != "header" || scheme.Name != "X-Telegram-Init-Data" {
					t.Fatal("expected Telegram initData")
				}
				checked = true
				if req.Header.Get(scheme.Name) == "" {
					return unauthenticated
				}
				return nil
			}
			if input.SecurityScheme.Type != "http" || input.SecurityScheme.Scheme != "bearer" {
				t.Fatal("expected HTTP bearer authentication")
			}
			checked = true
			if req.Header.Get("Authorization") != bearer[req.Host] {
				return unauthenticated
			}
			return nil
		},
	}
	request := &openapi3filter.RequestValidationInput{
		Request: req, Route: route, PathParams: params, Options: options,
	}
	requestErr := openapi3filter.ValidateRequest(t.Context(), request)
	if !checked {
		t.Fatal("missing authentication requirement")
	}
	response := &openapi3filter.ResponseValidationInput{
		RequestValidationInput: request, Status: c.Status, Options: options,
		Header: http.Header{"Content-Type": {"application/json"}},
	}
	responseErr := openapi3filter.ValidateResponse(t.Context(), response.SetBodyBytes(c.Response))
	var invalid string
	switch {
	case requestErr != nil && responseErr != nil:
		t.Fatalf("both request and response failed: %v, %v", requestErr, responseErr)
	case errors.Is(requestErr, unauthenticated):
		invalid = "auth"
	case requestErr != nil:
		invalid = "request"
	case responseErr != nil:
		invalid = "response"
	}
	if invalid != c.Invalid {
		t.Fatalf("expected invalid=%q, got %q (request: %v, response: %v)", c.Invalid, invalid, requestErr, responseErr)
	}
}

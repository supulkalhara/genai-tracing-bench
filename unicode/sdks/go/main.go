// What unit does the Go OpenTelemetry SDK count an attribute length limit in?
//
// Reads ../../results/corpus.jsonl, sets each text as a span attribute under a range of
// AttributeValueLengthLimit values, and reports what the SDK kept. The limit is applied by
// the SDK itself; we read the span back from the in-memory exporter.
//
//	go run . > ../../results/sdk-go.jsonl
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"unicode/utf8"

	"go.opentelemetry.io/otel/attribute"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
)

type rec struct {
	ID     string `json:"id"`
	Lang   string `json:"lang"`
	Script string `json:"script"`
	Src    string `json:"src"`
	Text   string `json:"text"`
}

type out struct {
	SDK      string `json:"sdk"`
	ID       string `json:"id"`
	Lang     string `json:"lang"`
	Script   string `json:"script"`
	Src      string `json:"src"`
	Limit    int    `json:"limit"`
	SrcRunes int    `json:"src_runes"`
	SrcBytes int    `json:"src_bytes"`
	Runes    int    `json:"kept_runes"`
	Bytes    int    `json:"kept_bytes"`
	Exact    bool   `json:"exact"`
	Valid    bool   `json:"valid_utf8"`
}

var limits = []int{32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 2048, 4096}

func main() {
	path := "../../results/corpus.jsonl"
	if len(os.Args) > 1 {
		path = os.Args[1]
	}
	f, err := os.Open(path)
	if err != nil {
		panic(err)
	}
	defer f.Close()
	var texts []rec
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		var r rec
		if err := json.Unmarshal(sc.Bytes(), &r); err == nil {
			texts = append(texts, r)
		}
	}
	fmt.Fprintf(os.Stderr, "%d texts\n", len(texts))

	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	enc := json.NewEncoder(w)

	for _, lim := range limits {
		exp := tracetest.NewInMemoryExporter()
		tp := sdktrace.NewTracerProvider(
			sdktrace.WithSyncer(exp),
			sdktrace.WithRawSpanLimits(sdktrace.SpanLimits{
				AttributeValueLengthLimit:   lim,
				AttributeCountLimit:         128,
				EventCountLimit:             128,
				LinkCountLimit:              128,
				AttributePerEventCountLimit: 128,
				AttributePerLinkCountLimit:  128,
			}),
		)
		tr := tp.Tracer("unicode-study")
		for _, r := range texts {
			_, s := tr.Start(context.Background(), "chat")
			s.SetAttributes(attribute.String("gen_ai.input.messages", r.Text))
			s.End()
		}
		spans := exp.GetSpans()
		for i, sp := range spans {
			kept := ""
			for _, kv := range sp.Attributes {
				if string(kv.Key) == "gen_ai.input.messages" {
					kept = kv.Value.AsString()
				}
			}
			r := texts[i]
			enc.Encode(out{
				SDK: "go", ID: r.ID, Lang: r.Lang, Script: r.Script, Src: r.Src, Limit: lim,
				SrcRunes: utf8.RuneCountInString(r.Text), SrcBytes: len(r.Text),
				Runes: utf8.RuneCountInString(kept), Bytes: len(kept),
				Exact: kept == r.Text, Valid: utf8.ValidString(kept),
			})
		}
		_ = tp.Shutdown(context.Background())
		fmt.Fprintf(os.Stderr, "limit %d done\n", lim)
	}
}

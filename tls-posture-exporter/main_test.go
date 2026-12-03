package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"math/big"
	"net"
	"strings"
	"testing"
	"time"
)

// serve starts a TLS server with cfg on localhost and returns host and port.
func serve(t *testing.T, cfg *tls.Config) (string, string) {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	tmpl := &x509.Certificate{SerialNumber: big.NewInt(1), NotAfter: time.Now().Add(time.Hour), DNSNames: []string{"localhost"}}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	cfg.Certificates = []tls.Certificate{{Certificate: [][]byte{der}, PrivateKey: key}}

	ln, err := tls.Listen("tcp", "127.0.0.1:0", cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { ln.Close() })
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go func() { c.(*tls.Conn).Handshake(); c.Close() }()
		}
	}()
	host, port, _ := net.SplitHostPort(ln.Addr().String())
	return host, port
}

func TestProbe(t *testing.T) {
	for _, tc := range []struct {
		name    string
		server  *tls.Config
		accepts map[string]bool
		group   string
	}{
		{
			name:    "accepts everything",
			server:  &tls.Config{MinVersion: tls.VersionTLS12},
			accepts: map[string]bool{"tls12": true, "tls13_pq": true, "tls13_classical": true},
			group:   "X25519MLKEM768",
		},
		{
			name:    "requires TLS 1.3",
			server:  &tls.Config{MinVersion: tls.VersionTLS13},
			accepts: map[string]bool{"tls12": false, "tls13_pq": true, "tls13_classical": true},
			group:   "X25519MLKEM768",
		},
		{
			name:    "requires PQ",
			server:  &tls.Config{MinVersion: tls.VersionTLS13, CurvePreferences: []tls.CurveID{tls.X25519MLKEM768}},
			accepts: map[string]bool{"tls12": false, "tls13_pq": true, "tls13_classical": false},
			group:   "X25519MLKEM768",
		},
		{
			name:    "no PQ",
			server:  &tls.Config{CurvePreferences: []tls.CurveID{tls.X25519, tls.CurveP256}},
			accepts: map[string]bool{"tls12": true, "tls13_pq": false, "tls13_classical": true},
			group:   "X25519",
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			host, port := serve(t, tc.server)
			res := probe(context.Background(), "default", host, port)
			if !res.success {
				t.Fatalf("default handshake failed: %s", res.failReason)
			}
			for v, want := range tc.accepts {
				if got, ok := res.accepts[v]; !ok || got != want {
					t.Errorf("%s: got %v (reported %v), want %v", v, got, ok, want)
				}
			}
			if res.info["group"] != tc.group {
				t.Errorf("group: got %s, want %s", res.info["group"], tc.group)
			}
			if res.info["cert_key"] != "ECDSA-P-256" || res.certPQ {
				t.Errorf("cert: got %s pq=%v", res.info["cert_key"], res.certPQ)
			}
		})
	}
}

func TestUnreachableReportsNoVariants(t *testing.T) {
	ln, _ := net.Listen("tcp", "127.0.0.1:0")
	host, port, _ := net.SplitHostPort(ln.Addr().String())
	ln.Close()
	res := probe(context.Background(), "default", host, port)
	if res.success || len(res.accepts) != 0 {
		t.Fatalf("got success=%v accepts=%v", res.success, res.accepts)
	}
	var b strings.Builder
	writeMetrics(&b, "default", res)
	if !strings.Contains(b.String(), "probe_success 0") || strings.Contains(b.String(), "tls_posture_handshake_success") {
		t.Fatalf("unexpected metrics:\n%s", b.String())
	}
}

func TestParseTarget(t *testing.T) {
	for in, want := range map[string]string{
		"ha.example.com":                "ha.example.com 443",
		"ha.example.com:8443":           "ha.example.com 8443",
		"https://ha.example.com/":       "ha.example.com 443",
		"https://ha.example.com:9443/x": "ha.example.com 9443",
	} {
		h, p, err := parseTarget(in)
		if err != nil || h+" "+p != want {
			t.Errorf("%s: got %s %s %v, want %s", in, h, p, err, want)
		}
	}
}

// tls-posture-exporter is a blackbox-style Prometheus exporter that reports
// which TLS versions and key exchanges a server accepts: whether it requires
// TLS 1.3, and whether it supports or requires post-quantum (ML-KEM hybrid)
// key exchange. It only does TLS handshakes; it never sends an HTTP request,
// so login redirects (Cloudflare Access, Authentik) do not affect the result.
//
// GET /probe?target=<host[:port] or URL>&module=<default|origin|edge>
package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/rsa"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/asn1"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"
)

var (
	listen         = flag.String("listen", ":8080", "address to serve /probe and /healthz on")
	originAddress  = flag.String("origin-address", "", "host:port the origin module dials, e.g. the ingress controller Service; the target is sent as SNI")
	edgeResolver   = flag.String("edge-resolver", "1.1.1.1:53", "DNS server the edge module resolves targets with, so split DNS cannot send it to the LAN")
	defaultTimeout = flag.Duration("timeout", 10*time.Second, "probe timeout when Prometheus sends none")
)

var (
	pqGroups        = []tls.CurveID{tls.X25519MLKEM768, tls.SecP256r1MLKEM768, tls.SecP384r1MLKEM1024}
	classicalGroups = []tls.CurveID{tls.X25519, tls.CurveP256, tls.CurveP384, tls.CurveP521}
)

// Each variant is one handshake restricted to a set of versions or groups.
// Whether the server accepts it tells what the server requires.
var variants = []struct {
	name     string
	min, max uint16
	groups   []tls.CurveID
}{
	{"tls12", tls.VersionTLS10, tls.VersionTLS12, nil},
	{"tls13_pq", tls.VersionTLS13, tls.VersionTLS13, pqGroups},
	{"tls13_classical", tls.VersionTLS13, tls.VersionTLS13, classicalGroups},
}

var errNotPublished = errors.New("not in public DNS")

type result struct {
	published  bool              // false: the edge module found no public DNS record
	success    bool              // the default handshake worked
	accepts    map[string]bool   // variant -> handshake worked; missing = TCP connect failed
	info       map[string]string // the default handshake: version, group, cipher, cert
	certPQ     bool
	durationS  float64
	failReason string
}

func main() {
	flag.Parse()
	http.HandleFunc("/probe", handleProbe)
	http.HandleFunc("/healthz", func(w http.ResponseWriter, _ *http.Request) { io.WriteString(w, "ok\n") })
	log.Printf("listening on %s", *listen)
	log.Fatal(http.ListenAndServe(*listen, nil))
}

func handleProbe(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	host, port, err := parseTarget(q.Get("target"))
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	module := q.Get("module")
	if module != "" && module != "default" && module != "origin" && module != "edge" {
		http.Error(w, "unknown module "+strconv.Quote(module), http.StatusBadRequest)
		return
	}
	if module == "origin" && *originAddress == "" {
		http.Error(w, "module origin needs -origin-address", http.StatusBadRequest)
		return
	}

	timeout := *defaultTimeout
	if s, err := strconv.ParseFloat(r.Header.Get("X-Prometheus-Scrape-Timeout-Seconds"), 64); err == nil && s > 1 {
		timeout = time.Duration((s - 0.5) * float64(time.Second))
	}
	ctx, cancel := context.WithTimeout(r.Context(), timeout)
	defer cancel()

	res := probe(ctx, module, host, port)
	if res.failReason != "" {
		log.Printf("probe %s module=%s: %s", host, module, res.failReason)
	}
	w.Header().Set("Content-Type", "text/plain; version=0.0.4")
	writeMetrics(w, module, res)
}

// parseTarget accepts host, host:port or a URL (the Prometheus Operator's
// ingress discovery passes https://host/path). The port defaults to 443.
func parseTarget(t string) (host, port string, err error) {
	if t == "" {
		return "", "", errors.New("missing target")
	}
	if strings.Contains(t, "://") {
		u, err := url.Parse(t)
		if err != nil {
			return "", "", err
		}
		host, port = u.Hostname(), u.Port()
	} else if h, p, err := net.SplitHostPort(t); err == nil {
		host, port = h, p
	} else {
		host = t
	}
	if host == "" {
		return "", "", fmt.Errorf("no host in target %q", t)
	}
	if port == "" {
		port = "443"
	}
	return host, port, nil
}

func probe(ctx context.Context, module, host, port string) (res result) {
	start := time.Now()
	res = result{published: true, accepts: map[string]bool{}}
	defer func() { res.durationS = time.Since(start).Seconds() }()

	addr, err := dialAddress(ctx, module, host, port)
	if errors.Is(err, errNotPublished) {
		res.published = false
		return res
	}
	if err != nil {
		res.failReason = err.Error()
		return res
	}

	// The default handshake is what a current Go client gets, the same TLS
	// stack cloudflared uses to reach the origin.
	st, err := handshake(ctx, addr, &tls.Config{ServerName: host, InsecureSkipVerify: true})
	if err != nil {
		res.failReason = "default handshake: " + err.Error()
		return res
	}
	res.success = true
	res.info = connectionInfo(st)
	res.certPQ = isPQCert(st.PeerCertificates[0])

	for _, v := range variants {
		_, err := handshake(ctx, addr, &tls.Config{
			ServerName:         host,
			InsecureSkipVerify: true,
			MinVersion:         v.min,
			MaxVersion:         v.max,
			CurvePreferences:   v.groups,
		})
		var dialErr *dialError
		if errors.As(err, &dialErr) {
			// The server was not reached, so this says nothing about what it
			// accepts: leave the variant out rather than report a rejection.
			res.failReason = v.name + ": " + err.Error()
			continue
		}
		res.accepts[v.name] = err == nil
	}
	return res
}

func dialAddress(ctx context.Context, module, host, port string) (string, error) {
	switch module {
	case "origin":
		return *originAddress, nil
	case "edge":
		r := &net.Resolver{PreferGo: true, Dial: func(ctx context.Context, network, _ string) (net.Conn, error) {
			var d net.Dialer
			return d.DialContext(ctx, network, *edgeResolver)
		}}
		ips, err := r.LookupIP(ctx, "ip4", host)
		var dnsErr *net.DNSError
		if errors.As(err, &dnsErr) && dnsErr.IsNotFound || err == nil && len(ips) == 0 {
			return "", errNotPublished
		}
		if err != nil {
			return "", err
		}
		return net.JoinHostPort(ips[0].String(), port), nil
	default:
		return net.JoinHostPort(host, port), nil
	}
}

type dialError struct{ err error }

func (e *dialError) Error() string { return "connect: " + e.err.Error() }
func (e *dialError) Unwrap() error { return e.err }

func handshake(ctx context.Context, addr string, cfg *tls.Config) (*tls.ConnectionState, error) {
	var d net.Dialer
	conn, err := d.DialContext(ctx, "tcp", addr)
	if err != nil {
		return nil, &dialError{err}
	}
	defer conn.Close()
	tc := tls.Client(conn, cfg)
	if err := tc.HandshakeContext(ctx); err != nil {
		return nil, err
	}
	st := tc.ConnectionState()
	return &st, nil
}

func connectionInfo(st *tls.ConnectionState) map[string]string {
	group := "none" // TLS 1.2 with RSA key transport
	if st.CurveID != 0 {
		group = st.CurveID.String()
	}
	cert := st.PeerCertificates[0]
	return map[string]string{
		"version":        tls.VersionName(st.Version),
		"group":          group,
		"cipher":         tls.CipherSuiteName(st.CipherSuite),
		"cert_key":       certKey(cert),
		"cert_signature": certSignature(cert),
	}
}

func certKey(c *x509.Certificate) string {
	switch k := c.PublicKey.(type) {
	case *rsa.PublicKey:
		return fmt.Sprintf("RSA-%d", k.N.BitLen())
	case *ecdsa.PublicKey:
		return "ECDSA-" + k.Curve.Params().Name
	}
	if c.PublicKeyAlgorithm != x509.UnknownPublicKeyAlgorithm {
		return c.PublicKeyAlgorithm.String()
	}
	var spki struct {
		Algorithm pkix.AlgorithmIdentifier
		Key       asn1.BitString
	}
	if _, err := asn1.Unmarshal(c.RawSubjectPublicKeyInfo, &spki); err != nil {
		return "unknown"
	}
	return spki.Algorithm.Algorithm.String()
}

func certSignature(c *x509.Certificate) string {
	if c.SignatureAlgorithm != x509.UnknownSignatureAlgorithm {
		return c.SignatureAlgorithm.String()
	}
	var outer struct {
		TBS       asn1.RawValue
		Algorithm pkix.AlgorithmIdentifier
		Signature asn1.BitString
	}
	if _, err := asn1.Unmarshal(c.Raw, &outer); err != nil {
		return "unknown"
	}
	return outer.Algorithm.Algorithm.String()
}

// isPQCert: the leaf key is ML-DSA, or an OID Go does not know yet from the
// NIST arc 2.16.840.1.101.3.4.3.17-46 (ML-DSA, SLH-DSA and their pre-hash forms).
func isPQCert(c *x509.Certificate) bool {
	key := certKey(c)
	if strings.HasPrefix(key, "ML-DSA") {
		return true
	}
	rest, ok := strings.CutPrefix(key, "2.16.840.1.101.3.4.3.")
	n, err := strconv.Atoi(rest)
	return ok && err == nil && n >= 17 && n <= 46
}

var labelEscaper = strings.NewReplacer(`\`, `\\`, `"`, `\"`, "\n", `\n`)

func writeMetrics(w io.Writer, module string, res result) {
	gauge := func(name, help, labels string, v float64) {
		fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s gauge\n%s%s %g\n", name, help, name, name, labels, v)
	}
	b := func(v bool) float64 {
		if v {
			return 1
		}
		return 0
	}

	gauge("probe_duration_seconds", "How long the probe took.", "", res.durationS)
	if module == "edge" {
		gauge("tls_posture_published", "Whether the target resolves in public DNS (edge module); if not, nothing else is reported.", "", b(res.published))
	}
	if !res.published {
		return
	}
	gauge("probe_success", "Whether a TLS handshake with default client settings succeeded.", "", b(res.success))
	if !res.success {
		return
	}

	name := "tls_posture_handshake_success"
	fmt.Fprintf(w, "# HELP %s Whether a handshake restricted to the variant succeeded. tls12: TLS 1.2 or older; tls13_pq: TLS 1.3 with only ML-KEM hybrid key exchanges; tls13_classical: TLS 1.3 with only classical ECDHE.\n# TYPE %s gauge\n", name, name)
	for _, v := range variants {
		if ok, found := res.accepts[v.name]; found {
			fmt.Fprintf(w, "%s{variant=\"%s\"} %g\n", name, v.name, b(ok))
		}
	}

	var labels []string
	for _, k := range []string{"version", "group", "cipher", "cert_key", "cert_signature"} {
		labels = append(labels, fmt.Sprintf(`%s="%s"`, k, labelEscaper.Replace(res.info[k])))
	}
	gauge("tls_posture_info", "What a client with default settings negotiates, and the leaf certificate's algorithms.", "{"+strings.Join(labels, ",")+"}", 1)
	gauge("tls_posture_cert_post_quantum", "Whether the leaf certificate has a post-quantum (ML-DSA or SLH-DSA) key.", "", b(res.certPQ))
}

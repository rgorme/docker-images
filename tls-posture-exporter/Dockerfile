FROM golang:1.27-alpine AS build

WORKDIR /src
COPY go.mod *.go ./
RUN CGO_ENABLED=0 go test ./... \
 && CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /tls-posture-exporter .

FROM gcr.io/distroless/static-debian13:nonroot
COPY --from=build /tls-posture-exporter /tls-posture-exporter
EXPOSE 8080
ENTRYPOINT ["/tls-posture-exporter"]

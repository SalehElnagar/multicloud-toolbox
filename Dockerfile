# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391 AS ubuntu

FROM ubuntu AS certificate-bootstrap
# The minimal base has no CA bundle. BuildKit fetches the pinned package over HTTPS.
ADD --checksum=sha256:6feae1120bdccd6ed2c8895b965f83868e6d9bbe02ea95a37c1546ac86608364 https://snapshot.ubuntu.com/ubuntu/20261205T120000Z/pool/main/c/ca-certificates/ca-certificates_20261130ubuntu0.24.04.1_all.deb /bootstrap/ca-certificates.deb
RUN dpkg-deb --extract /bootstrap/ca-certificates.deb /bootstrap/extracted \
    && cat /bootstrap/extracted/usr/share/ca-certificates/mozilla/*.crt > /bootstrap/ca-certificates.crt

FROM ubuntu AS runtime-base
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
COPY image/ubuntu.sources /etc/apt/sources.list.d/ubuntu.sources
RUN --mount=from=certificate-bootstrap,source=/bootstrap/ca-certificates.crt,target=/tmp/bootstrap-ca-certificates.crt \
    apt-get -o Acquire::https::CaInfo=/tmp/bootstrap-ca-certificates.crt \
      -o Acquire::Retries=2 -o APT::Update::Error-Mode=any update \
    && export DEBIAN_FRONTEND=noninteractive \
    && apt-get -o Acquire::https::CaInfo=/tmp/bootstrap-ca-certificates.crt -o Acquire::Retries=2 upgrade -y \
    && apt-get -o Acquire::https::CaInfo=/tmp/bootstrap-ca-certificates.crt -o Acquire::Retries=2 install -y --no-install-recommends \
      bash bash-completion ca-certificates curl dnsutils git groff-base jq less libicu74 \
      openssh-client openssl python3-venv unzip \
    && rm -rf /var/lib/apt/lists/*

FROM runtime-base AS downloads
ARG TARGETARCH
RUN --mount=type=bind,source=image/download.py,target=/build/download.py \
    --mount=type=bind,source=image/artifacts.tsv,target=/build/artifacts.tsv \
    python3 /build/download.py "${TARGETARCH}" /build/artifacts.tsv /downloads

FROM --platform=$BUILDPLATFORM golang:1.27.4-bookworm@sha256:ce59b41415e2524ae99926fe1f37ce48ba8c194dcbd2a56a65436cdcefa2bd34 AS go-base
ARG TARGETARCH
WORKDIR /src
ENV CGO_ENABLED=0 \
    GOOS=linux \
    GOFLAGS=-mod=readonly \
    GOWORK=off \
    GOPROXY=https://proxy.golang.org \
    GOSUMDB=sum.golang.org \
    GOTOOLCHAIN=local \
    GOTELEMETRY=off

FROM go-base AS go-tools-build
COPY image/go-tools/ /build/go-tools/
RUN --mount=from=downloads,source=/downloads,target=/downloads \
    bash /build/go-tools/build.sh prepare
RUN --network=none GOARCH="${TARGETARCH}" bash /build/go-tools/build.sh compile

FROM runtime-base AS azure-downloads
ARG TARGETARCH
RUN --mount=type=bind,source=image/download.py,target=/build/download.py \
    --mount=type=bind,source=image/azure/artifacts.tsv,target=/build/artifacts.tsv \
    python3 /build/download.py "${TARGETARCH}" /build/artifacts.tsv /downloads

FROM runtime-base AS google-downloads
ARG TARGETARCH
RUN --mount=type=bind,source=image/download.py,target=/build/download.py \
    --mount=type=bind,source=image/google/artifacts.tsv,target=/build/artifacts.tsv \
    python3 /build/download.py "${TARGETARCH}" /build/artifacts.tsv /downloads

FROM go-base AS google-build
WORKDIR /src/google
COPY image/google/build-gke.sh image/google/gke-dependencies.patch image/google/crc32c.go /build/google/
RUN --mount=from=google-downloads,source=/downloads,target=/downloads \
    bash /build/google/build-gke.sh prepare /downloads
RUN --network=none GOARCH="${TARGETARCH}" bash /build/google/build-gke.sh build /out/google

FROM runtime-base AS aws-downloads
ARG TARGETARCH
RUN --mount=type=bind,source=image/download.py,target=/build/download.py \
    --mount=type=bind,source=image/aws-artifacts.tsv,target=/build/artifacts.tsv \
    python3 /build/download.py "${TARGETARCH}" /build/artifacts.tsv /downloads

FROM runtime-base AS aws-build
RUN --network=none --mount=from=aws-downloads,source=/downloads,target=/downloads \
    --mount=type=bind,source=image,target=/build/image \
    /bin/bash /build/image/install-aws.sh

FROM runtime-base
ARG TARGETARCH
RUN --network=none --mount=from=downloads,source=/downloads,target=/downloads \
    --mount=from=azure-downloads,source=/downloads,target=/azure-downloads \
    --mount=from=google-downloads,source=/downloads,target=/google-downloads \
    --mount=from=google-build,source=/out/google,target=/google-build \
    --mount=type=bind,source=image,target=/build/image \
    /bin/bash /build/image/install.sh "${TARGETARCH}"

COPY LICENSE /usr/local/share/licenses/multicloud-toolbox/project/LICENSE
COPY image/google/build-gke.sh /usr/local/share/multicloud-toolbox/google/build-gke.sh
COPY --from=go-tools-build /out/ /
COPY --from=aws-build /opt/aws-cli /opt/aws-cli
COPY --from=aws-build /usr/local/share/licenses/multicloud-toolbox/aws/ /usr/local/share/licenses/multicloud-toolbox/aws/
RUN ln -s /opt/aws-cli/bin/aws /opt/aws-cli/bin/aws_completer /usr/local/bin/ \
    && groupmod --new-name toolbox ubuntu \
    && usermod --login toolbox --home /home/toolbox --comment 'Toolbox user' --groups '' ubuntu \
    && rm -rf /home/ubuntu \
    && install -d -o toolbox -g toolbox -m 0700 /home/toolbox /home/toolbox/.cache \
    && install -d -o toolbox -g toolbox -m 0755 /workspace

ENV HOME=/home/toolbox \
    LANG=C.UTF-8 \
    AZURE_BICEP_CHECK_VERSION=false \
    AZURE_BICEP_USE_BINARY_FROM_PATH=true \
    AZURE_CORE_COLLECT_TELEMETRY=no \
    CHECKPOINT_DISABLE=1 \
    CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK=true \
    CLOUDSDK_CORE_DISABLE_USAGE_REPORTING=true

USER toolbox
WORKDIR /workspace
CMD ["/bin/bash"]

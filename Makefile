IMAGE ?= multicloud-toolbox:dev
.PHONY: build test test-infra validate

build:
	docker build --tag "$(IMAGE)" .

test:
	bash tests/run.sh "$(IMAGE)"

test-infra:
	bash tests/infra.sh "$(IMAGE)"

validate: build
	bash tests/run.sh "$(IMAGE)"

"""The 12-repo fixture workspace (P4-01): four ecosystems, cross-repo dependencies of
every kind the readers cover, and the manifest forms they must refuse.

    python3 tests/fixtures/workspace12/gen.py <dest>

Deterministic: fixed author, committer and dates, so every run gives the same commit
ids. Each repo has `origin` pointing at https://github.com/acme/<id>.git (never
fetched) and `refs/remotes/origin/main` plus `origin/HEAD` set locally, so the base
ref resolves offline. `declared.json` beside the repos is the operator's declared-key
list. The expected edges are hand-written in expectation.json (P4-02), not derived
from this file.
"""
import json
import os
import subprocess
import sys

DATE = "2026-01-01T00:00:00+00:00"
ENV = {"GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
       "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
       "GIT_AUTHOR_DATE": DATE, "GIT_COMMITTER_DATE": DATE, "GIT_CONFIG_NOSYSTEM": "1",
       "GIT_CONFIG_GLOBAL": os.devnull}

POM_PARENT = """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>com.acme</groupId>
  <artifactId>acme-parent</artifactId>
  <version>3.0.0</version>
  <packaging>pom</packaging>
  <properties>
    <core.version>1.4.0</core.version>
    <java.version>21</java.version>
  </properties>
</project>
"""

REPOS = {
    # --- JVM -----------------------------------------------------------------------
    "acme-parent": {"pom.xml": POM_PARENT},
    "core-lib": {
        "pom.xml": """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <parent>
    <groupId>com.acme</groupId>
    <artifactId>acme-parent</artifactId>
    <version>3.0.0</version>
    <relativePath>../acme-parent/pom.xml</relativePath>
  </parent>
  <artifactId>core-lib</artifactId>
  <version>${core.version}</version>
  <dependencies>
    <dependency>
      <groupId>junit</groupId>
      <artifactId>junit</artifactId>
      <version>4.13.2</version>
      <scope>test</scope>
    </dependency>
  </dependencies>
</project>
""",
        "src/main/java/com/acme/core/Money.java": "package com.acme.core;\npublic final class Money {}\n",
        "src/test/java/com/acme/core/MoneyTest.java": "package com.acme.core;\nclass MoneyTest {}\n",
    },
    "billing-svc": {
        "pom.xml": """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <parent>
    <groupId>com.acme</groupId>
    <artifactId>acme-parent</artifactId>
    <version>3.0.0</version>
  </parent>
  <artifactId>billing-svc</artifactId>
  <version>2.1.0</version>
  <dependencyManagement>
    <dependencies>
      <dependency>
        <groupId>com.acme</groupId>
        <artifactId>core-lib</artifactId>
        <version>${core.version}</version>
      </dependency>
    </dependencies>
  </dependencyManagement>
  <dependencies>
    <dependency>
      <groupId>com.acme</groupId>
      <artifactId>core-lib</artifactId>
    </dependency>
  </dependencies>
</project>
""",
        "src/main/resources/application.properties": "billing.url=${BILLING_API_URL}\n",
        "src/main/java/com/acme/billing/Api.java": "package com.acme.billing;\npublic class Api {}\n",
    },
    "ledger-gradle": {
        "settings.gradle": "rootProject.name = 'ledger'\ninclude 'app', 'api'\n",
        "build.gradle": "allprojects {\n    group = 'com.acme'\n    version = '5.0.0'\n}\n",
        "gradle/libs.versions.toml": """[versions]
core = "1.4.0"

[libraries]
core = { module = "com.acme:core-lib", version.ref = "core" }
guava = "com.google.guava:guava:33.0.0-jre"
""",
        "app/build.gradle": """plugins {
    id 'java'
}

dependencies {
    implementation libs.core
    implementation libs.guava
    implementation 'com.acme:billing-svc:2.1.0'
    implementation project(':api')
}
""",
        "api/build.gradle": "plugins {\n    id 'java-library'\n}\n",
        "app/src/main/proto/ledger.proto": """syntax = "proto3";
package acme.ledger.v1;
import "acme/billing/v1/billing.proto";
message Entry { string id = 1; }
""",
    },
    "reports-kts": {
        "settings.gradle.kts": "rootProject.name = \"reports\"\n",
        "build.gradle.kts": """plugins {
    java
}

group = "com.acme"
version = "0.9.0"

dependencies {
    listOf("com.acme:ledger:5.0.0", "com.acme:core-lib:1.4.0").forEach { implementation(it) }
}
""",
    },
    # --- JS/TS ---------------------------------------------------------------------
    "ui-kit": {
        "package.json": json.dumps({"name": "@acme/ui-kit", "version": "2.3.0",
                                    "dependencies": {"react": "^18.3.1"}}, indent=2) + "\n",
        "src/index.ts": "export const Button = 1;\n",
    },
    "web-app": {
        "package.json": json.dumps({"name": "@acme/web-app", "private": True,
                                    "workspaces": ["packages/*"],
                                    "dependencies": {"@acme/ui-kit": "^2.3.0",
                                                     "@acme/api-client": "workspace:*"},
                                    "devDependencies": {"typescript": "^5.6.0"}}, indent=2) + "\n",
        "packages/api-client/package.json": json.dumps({"name": "@acme/api-client",
                                                        "version": "0.1.0"}, indent=2) + "\n",
        "tsconfig.json": json.dumps({"compilerOptions": {"paths": {
            "@client/*": ["packages/api-client/src/*"]}}}, indent=2) + "\n",
        "api/billing-client.yaml": """openapi: 3.0.3
info:
  title: Billing client
  version: 1.0.0
paths:
  /invoices:
    get:
      responses:
        '200':
          $ref: 'https://github.com/acme/contracts/blob/main/billing.yaml#/components/responses/Invoices'
""",
    },
    # --- Python --------------------------------------------------------------------
    "py-common": {
        "pyproject.toml": """[project]
name = "acme_common"
version = "1.2.0"
dependencies = ["requests>=2.31"]
""",
        "acme_common/__init__.py": "__all__ = ['VERSION']\nVERSION = '1.2.0'\n",
        "tests/test_version.py": "def test_version():\n    pass\n",
    },
    "py-service": {
        "pyproject.toml": """[tool.poetry]
name = "acme-service"
version = "0.4.0"

[tool.poetry.dependencies]
python = "^3.11"
acme-common = "^1.2"
""",
        "requirements.txt": "-r requirements/base.txt\n",
        "requirements/base.txt": "Acme.Proto_Py==1.2.0\n# pinned by ops\nuvicorn>=0.30\n",
        "compose.yaml": """services:
  api:
    build: .
    image: ghcr.io/acme/py-service:1.4
    depends_on:
      - db
    environment:
      DATABASE_URL: postgres://db/app
  db:
    image: postgres:16
""",
    },
    # --- infra and contracts ---------------------------------------------------------
    "contracts": {
        "billing.yaml": """openapi: 3.0.3
info:
  title: Billing API
  version: 2.0.0
servers:
  - url: https://billing.acme.example
paths:
  /invoices:
    get:
      summary: List invoices
  /invoices/{id}:
    get:
      summary: One invoice
""",
        "proto/acme/billing/v1/billing.proto": """syntax = "proto3";
package acme.billing.v1;
service Billing {
  rpc GetInvoice (InvoiceRequest) returns (Invoice);
}
message InvoiceRequest { string id = 1; }
message Invoice { string id = 1; }
""",
    },
    "infra-modules": {
        "modules/network/main.tf": """variable "cidr" {
  type = string
}

resource "aws_vpc" "this" {
  cidr_block = var.cidr
}
""",
        "modules/dns/main.tf": "variable \"zone\" {\n  type = string\n}\n",
        "versions.tf": """terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}
""",
    },
    "infra-live": {
        "main.tf": """module "net" {
  source = "git::https://github.com/acme/infra-modules.git//modules/network?ref=v1.4.0"
  cidr   = "10.0.0.0/16"
}
""",
        "dns.tf": """module "dns" {
  source   = "git::https://github.com/acme/infra-modules.git//modules/dns?ref=v1.4.0"
  for_each = toset(["a", "b"])
  zone     = each.key
}
""",
        "compose.yaml": """services:
  billing-proxy:
    image: ghcr.io/acme/py-service:1.4
    environment:
      BILLING_API_URL: https://billing.acme.example
""",
    },
}

DECLARED = {"keys": [{"key": "BILLING_API_URL", "provider": "billing-svc"}]}


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, env=dict(os.environ, **ENV), check=True,
                   capture_output=True)


def generate(dest):
    os.makedirs(dest, exist_ok=True)
    for rid, files in sorted(REPOS.items()):
        d = os.path.join(dest, rid)
        os.makedirs(d)
        git(d, "init", "-q", "-b", "main")
        for path, text in sorted(files.items()):
            p = os.path.join(d, path)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        git(d, "add", "-A")
        git(d, "commit", "-q", "-m", "fixture %s" % rid)
        git(d, "remote", "add", "origin", "https://github.com/acme/%s.git" % rid)
        git(d, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(d, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    with open(os.path.join(dest, "declared.json"), "w") as f:
        json.dump(DECLARED, f, indent=2)
    return sorted(REPOS)


def heads(dest):
    return {rid: subprocess.run(["git", "rev-parse", "HEAD"], cwd=os.path.join(dest, rid),
                                capture_output=True, text=True, check=True).stdout.strip()
            for rid in sorted(REPOS)}


if __name__ == "__main__":
    generate(sys.argv[1])
    print(json.dumps(heads(sys.argv[1]), indent=2))

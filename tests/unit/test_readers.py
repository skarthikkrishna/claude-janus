"""P4-05..P4-10: reader corpora and the property of spec 13.2: for every corpus file,
the reader gives exactly the expected facts; with a construct outside its subset
inserted, it gives the expected facts or `unparsed`, never a wrong fact."""
import json
import random
import unittest

from janus.readers import match, reader_versions


def kk(facts, kinds=("provides", "requires")):
    return sorted((f["kind"], f["key"]) for f in facts if f["kind"] in kinds)


def read(path, text, remote="github.com/acme/x"):
    return match(path).read(path, text, {"remote": remote})


def is_unparsed(facts):
    return len(facts) == 1 and facts[0]["kind"] == "unparsed"


# (path, text, expected (kind, key) pairs or "unparsed", out-of-subset insertions)
CORPUS = {
    "json": [
        ("package.json", json.dumps({"name": "@a/b", "dependencies": {"x": "1"},
                                     "devDependencies": {"y": "2"}, "peerDependencies": {"z": "3"}}),
         [("provides", "npm:@a/b"), ("requires", "npm:x"), ("requires", "npm:y"), ("requires", "npm:z")],
         ['{"name": ', '"dependencies": [', "\x00"]),
        ("package-lock.json", json.dumps({"packages": {"": {}, "node_modules/x": {"version": "1"}}}), [], []),
        ("tsconfig.json", json.dumps({"compilerOptions": {"paths": {"@a/*": ["src/*"]}}}), [], []),
        ("package.json", "[1, 2]", "unparsed", []),
    ],
    "requirements": [
        ("requirements.txt", "Flask_Login==0.6\n# c\n-r base.txt\nrequests[socks]>=2 ; python_version>'3'\n"
         "-e git+https://github.com/acme/py-common.git@v1#egg=acme_common\n--index-url https://x\n",
         [("requires", "pypi:acme-common"), ("requires", "pypi:flask-login"), ("requires", "pypi:requests")],
         ["@@@ nonsense", "==1.0"]),
        ("requirements/dev.txt", "pytest\n./local/pkg\n", [("requires", "pypi:pytest")], []),
    ],
    "toml": [
        ("pyproject.toml", '[project]\nname = "A.B_c"\ndependencies = ["x>=1", "Y[z]"]\n'
         '[project.optional-dependencies]\ndev = ["pytest"]\n',
         [("provides", "pypi:a-b-c"), ("requires", "pypi:pytest"), ("requires", "pypi:x"),
          ("requires", "pypi:y")], ["[project", "name = = 1", "= x"]),
        ("pyproject.toml", '[tool.poetry]\nname = "svc"\n[tool.poetry.dependencies]\npython = "^3.11"\n'
         'lib = "^1"\n[tool.poetry.group.dev.dependencies]\npytest = "*"\n',
         [("provides", "pypi:svc"), ("requires", "pypi:lib"), ("requires", "pypi:pytest")], []),
        ("gradle/libs.versions.toml", '[libraries]\na = "g:x:1"\nb = { module = "g:y", version = "2" }\n'
         'c = { group = "g", name = "z" }\n', [], ['[libraries\n']),
        ("pyproject.toml", "this is not toml = [", "unparsed", []),
    ],
    "maven": [
        ("pom.xml", "<project><groupId>g</groupId><artifactId>a</artifactId><version>1</version>"
         "<modules><module>m</module></modules><dependencies><dependency><groupId>x</groupId>"
         "<artifactId>y</artifactId></dependency></dependencies></project>",
         [("provides", "maven:g:a"), ("requires", "maven:x:y")], ["<unclosed>"]),
        ("pom.xml", "<project><parent><groupId>g</groupId><artifactId>p</artifactId></parent>"
         "<artifactId>a</artifactId><dependencyManagement><dependencies><dependency><groupId>x</groupId>"
         "<artifactId>bom</artifactId><scope>import</scope></dependency></dependencies>"
         "</dependencyManagement></project>", "unparsed", []),
        ("pom.xml", "<project><groupId>g</groupId><artifactId>a</artifactId><profiles><profile>"
         "<activation><property><name>env</name></property></activation></profile></profiles></project>",
         "unparsed", []),
        ("pom.xml", "<project><parent><groupId>g</groupId><artifactId>p</artifactId></parent>"
         "<artifactId>a</artifactId></project>",
         [("provides", "maven:g:a"), ("requires", "maven:g:p")], []),
    ],
    "gradle": [
        ("app/build.gradle", "dependencies {\n  implementation 'g:a:1'\n  api(\"g:b:2\")\n"
         "  testImplementation libs.junit.jupiter\n  implementation project(':x')\n}\n",
         [("requires", "catalog:junit-jupiter"), ("requires", "maven:g:a"), ("requires", "maven:g:b")],
         ["dependencies {\n  implementation(deps.lib)\n}\n", "dependencies {\n  ['a'].each { implementation it }\n}\n"]),
        ("build.gradle.kts", "dependencies {\n    listOf(\"a:b:1\").forEach { implementation(it) }\n}\n",
         "unparsed", []),
        ("settings.gradle", "rootProject.name = 'r'\ninclude 'a', ':b'\n", [], []),
    ],
    "yaml": [
        ("compose.yaml", "services:\n  web:\n    build: .\n    image: r.io/o/web:1\n  db:\n    image: postgres:16\n"
         "    depends_on:\n      - web\n    environment:\n      - A=1\n",
         [("provides", "image:r.io/o/web"), ("requires", "image:postgres")],
         ["x: &anchor 1", "y: *alias", "z: !tag 1", "w: {a: 1}", "v: [a, [b]]", "---\nservices: {}"]),
        ("api/openapi.yaml", "openapi: 3.0.0\ninfo:\n  title: T\n  version: '1'\npaths:\n  /a:\n    get:\n"
         "      description: |\n        long text: with colon\n      responses:\n        '200':\n"
         "          $ref: 'https://github.com/o/r/blob/main/x.yaml#/c'\n",
         [("provides", "openapi:github.com/acme/x/api/openapi.yaml"), ("requires", "openapi:github.com/o/r/x.yaml")],
         ["a: &x 1"]),
        (".github/ci.yml", "on: push\njobs:\n  a: &x {}\n", [], []),  # not a manifest: no facts
    ],
    "hcl": [
        ("main.tf", 'module "a" {\n  source = "git::https://github.com/o/m.git//modules/a?ref=v1"\n'
         '  x = var.y\n}\nresource "r" "n" {\n  y = var.z\n}\n',
         [("requires", "tf:github.com/o/m//modules/a")], []),
        ("main.tf", 'module "b" {\n  source  = "hashicorp/consul/aws"\n  version = "0.1"\n}\n',
         [("requires", "tf-registry:hashicorp/consul/aws")],
         ['module "c" {\n  source = "x"\n  count = 2\n}\n', 'module "d" {\n  source = local.s\n}\n']),
        ("modules/net/main.tf", 'variable "a" {}\n', [("provides", "tf:github.com/acme/x//modules/net")], []),
        ("main.tf", 'module "e" {\n  source = "./e"\n  for_each = toset([])\n}\n', "unparsed", []),
    ],
    "proto": [
        ("proto/a/b/c.proto", 'syntax = "proto3";\npackage a.b;\nimport "x/y.proto";\nservice S { rpc R (M) returns (M); }\n'
         "message M {}\n", [("provides", "proto:a/b/c.proto")], []),
    ],
}


class Corpus(unittest.TestCase):
    def test_each_reader_reproduces_its_corpus(self):
        for name, items in CORPUS.items():
            if name not in reader_versions():
                continue  # landed task by task (P4-05..P4-10)
            for path, text, want, _ in items:
                with self.subTest(reader=name, path=path, text=text[:40]):
                    self.assertEqual(match(path).name, name)
                    got = read(path, text)
                    if want == "unparsed":
                        self.assertTrue(is_unparsed(got), got)
                    else:
                        self.assertFalse(any(f["kind"] == "unparsed" for f in got), got)
                        self.assertEqual(kk(got), sorted(want))

    def test_outside_the_subset_is_unparsed_never_wrong(self):
        rng = random.Random(7)
        for name, items in CORPUS.items():
            if name not in reader_versions():
                continue
            for path, text, want, bad in items:
                if want == "unparsed":
                    continue
                lines = text.splitlines(keepends=True)
                for b in bad:
                    for _ in range(4):
                        at = rng.randrange(len(lines) + 1)
                        mutated = "".join(lines[:at]) + b + ("\n" if not b.endswith("\n") else "") + \
                            "".join(lines[at:])
                        with self.subTest(reader=name, insert=b[:30], at=at):
                            got = read(path, mutated)
                            self.assertTrue(is_unparsed(got) or kk(got) == sorted(want),
                                            (kk(got), sorted(want)))


if __name__ == "__main__":
    unittest.main()

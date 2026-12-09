"""P6-02, P6-03: exported surface per ecosystem. Each corpus: a removal, a signature
change and a pure addition are classified as such; for contracts, a new required field
or variable is breaking."""
import unittest

from janus import surface

JAVA = """package a;
public class Money {
    public Money add(Money other) { return this; }
    protected int cents() { return 0; }
    private void hidden() {}
    public static Money of(long c) { return null; }
}
"""
JS = """export function parse(text, opts) { return 1 }
export const VERSION = '1'
export class Router {}
function internal() {}
export { helper as aid }
"""
PY = """__all__ = ['greet', 'Bye']
def greet(name):
    return name
class Bye:
    pass
def _private():
    pass
def not_exported():
    pass
"""
OAS = """openapi: 3.0.3
info:
  title: T
  version: '1'
paths:
  /invoices:
    get:
      summary: list
components:
  schemas:
    Invoice:
      required:
        - id
      properties:
        id:
          type: string
        note:
          type: string
"""
PROTO = """syntax = "proto3";
message Invoice {
  string id = 1;
  int64 cents = 2;
}
service Billing {
  rpc Get (Invoice) returns (Invoice);
}
"""
TF = """variable "cidr" {
  type = string
}
variable "tags" {
  type    = map(string)
  default = {}
}
output "vpc_id" {
  value = aws_vpc.this.id
}
"""


def kinds(path, old, new):
    return surface.diff(surface.surface(path, old), surface.surface(path, new))


class Jvm(unittest.TestCase):
    def test_removal_change_addition(self):
        s = surface.surface("src/Money.java", JAVA)
        self.assertIn("method add(Money)", s)
        self.assertNotIn("method hidden()", s)
        d = kinds("src/Money.java", JAVA, JAVA.replace("    protected int cents() { return 0; }\n", ""))
        self.assertEqual(d["removed"], ["method cents()"])
        d = kinds("src/Money.java", JAVA, JAVA.replace("public static Money of(long c)", "public static Money of(int c)"))
        self.assertEqual((d["removed"], d["added"]), (["method of(long)"], ["method of(int)"]))
        d = kinds("src/Money.java", JAVA, JAVA.replace("    private void", "    public void neg() {}\n    private void"))
        self.assertEqual((surface.breaking(d), d["added"]), ([], ["method neg()"]))


class Js(unittest.TestCase):
    def test_removal_change_addition(self):
        self.assertEqual(sorted(surface.surface("src/index.js", JS)), ["Router", "VERSION", "aid", "parse"])
        self.assertEqual(kinds("src/index.js", JS, JS.replace("export class Router {}\n", ""))["removed"], ["Router"])
        self.assertEqual(kinds("src/index.js", JS, JS.replace("(text, opts)", "(text)"))["changed"], ["parse"])
        d = kinds("src/index.js", JS, JS + "export function more() {}\n")
        self.assertEqual((surface.breaking(d), d["added"]), ([], ["more"]))
        self.assertIsNone(surface.surface("test/x.test.js", JS))


class Python(unittest.TestCase):
    def test_removal_change_addition(self):
        self.assertEqual(sorted(surface.surface("pkg/api.py", PY)), ["Bye", "greet"])
        self.assertEqual(kinds("pkg/api.py", PY, PY.replace("def greet(name)", "def greet(name, loud)"))["changed"], ["greet"])
        self.assertEqual(kinds("pkg/api.py", PY, PY.replace("'greet', ", ""))["removed"], ["greet"])
        d = kinds("pkg/api.py", PY, PY.replace("['greet', 'Bye']", "['greet', 'Bye', 'extra']") + "def extra():\n    pass\n")
        self.assertEqual((surface.breaking(d), d["added"]), ([], ["extra"]))
        self.assertIsNone(surface.surface("tests/test_api.py", PY))


class Contracts(unittest.TestCase):
    def test_openapi_new_required_field_is_breaking(self):
        d = kinds("billing.yaml", OAS, OAS.replace("        - id\n", "        - id\n        - note\n"))
        self.assertEqual(d["changed"], ["schema Invoice.note"])
        added = OAS + "        due:\n          type: string\n"
        self.assertEqual(surface.breaking(kinds("billing.yaml", OAS, added)), [])
        req = OAS.replace("        - id\n", "        - id\n        - due\n") + "        due:\n          type: string\n"
        self.assertEqual(surface.breaking(kinds("billing.yaml", OAS, req)), ["schema Invoice.due"])
        self.assertEqual(kinds("billing.yaml", OAS, OAS.replace("    get:\n      summary: list\n", "    post:\n      summary: add\n"))["removed"],
                         ["GET /invoices"])

    def test_proto_terraform_and_declared_keys(self):
        d = kinds("a.proto", PROTO, PROTO.replace("int64 cents = 2", "int32 cents = 2"))
        self.assertEqual(d["changed"], ["field Invoice.cents"])
        d = kinds("a.proto", PROTO, PROTO.replace("}\nservice", "  string note = 3;\n}\nservice"))
        self.assertEqual((surface.breaking(d), d["added"]), ([], ["field Invoice.note"]))
        d = kinds("main.tf", TF, TF + 'variable "zone" {\n  type = string\n}\n')
        self.assertEqual(surface.breaking(d), ["variable zone"])       # a new required input
        d = kinds("main.tf", TF, TF.replace('output "vpc_id"', 'output "vpc"'))
        self.assertEqual(d["removed"], ["output vpc_id"])
        self.assertEqual(surface.diff(surface.declared("x BILLING_API_URL", ["BILLING_API_URL"]),
                                      surface.declared("x", ["BILLING_API_URL"]))["removed"], ["key BILLING_API_URL"])


if __name__ == "__main__":
    unittest.main()

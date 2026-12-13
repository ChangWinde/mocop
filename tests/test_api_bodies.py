from __future__ import annotations

import unittest
from typing import Any, Literal, get_args, get_origin, get_type_hints

from mocop import web
from mocop.api_manifest import WRITE_SCHEMAS
from mocop.api_schema import BodyField

_JSON_TYPES = {
    "alias": str,
    "enum": str,
    "text": str,
    "timestamp": str,
    "integer": int,
    "number": float,
}


class ApiBodyTests(unittest.TestCase):
    """Handlers trust their body's static type, so it must be the schema."""

    def test_every_write_handler_takes_exactly_its_published_schema(self) -> None:
        self.assertEqual(set(web.WRITE_HANDLERS), set(WRITE_SCHEMAS))
        for path, schema in WRITE_SCHEMAS.items():
            handler = web.WRITE_HANDLERS[path]
            (body,) = (
                hint
                for name, hint in get_type_hints(handler).items()
                if name not in {"self", "return"}
            )
            hints = get_type_hints(body)
            with self.subTest(path=path, body=body.__name__):
                self.assertEqual(set(hints), set(schema.fields))
                self.assertEqual(
                    body.__required_keys__,
                    frozenset(schema.fields) if schema.exact_keys else frozenset(),
                )
                for name, field in schema.fields.items():
                    self.assert_same_type(name, hints[name], field)

    def assert_same_type(self, name: str, hint: Any, field: BodyField) -> None:
        options = set(get_args(hint)) if get_origin(hint) is not Literal else {hint}
        if field.nullable:
            self.assertIn(type(None), options, name)
            hint = next(option for option in options if option is not type(None))
        if get_origin(hint) is Literal:
            self.assertEqual(get_args(hint), field.values, name)
        else:
            self.assertIs(hint, _JSON_TYPES[field.kind], name)


if __name__ == "__main__":
    unittest.main()

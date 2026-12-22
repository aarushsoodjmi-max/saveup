import warnings

from app.main import app


def test_openapi_operation_ids_are_unique():
    app.openapi_schema = None
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        schema = app.openapi()

    ids = [op["operationId"] for path in schema["paths"].values() for op in path.values()]
    assert len(ids) == len(set(ids))

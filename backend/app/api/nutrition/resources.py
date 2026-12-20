"""Read-only nutrition preview. POST avoids putting food queries in URL logs."""

from flask import request
from flask_restful import Resource

from app.api.common.responses import fail, success
from app.services.nutrition import resolve


class NutritionResource(Resource):
    def post(self):
        try:
            return success(resolve(request.get_json(silent=True)))
        except ValueError as exc:
            return fail(str(exc))

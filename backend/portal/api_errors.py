from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError as InputValidationError
from rest_framework.views import exception_handler as drf_handler


def exception_handler(exc, context):
    if isinstance(exc, InputValidationError):

        def messages(value, prefix=""):
            if isinstance(value, dict):
                return [
                    message
                    for key, child in value.items()
                    for message in messages(child, prefix + str(key) + ": ")
                ]
            if isinstance(value, list):
                return [message for child in value for message in messages(child, prefix)]
            return [prefix + str(value)]

        return Response({"detail": messages(exc.detail)}, status=400)
    if isinstance(exc, ValidationError):
        body = {"detail": exc.messages}
        if hasattr(exc, "error_dict"):
            body["fields"] = exc.message_dict
        return Response(body, status=400)
    if isinstance(exc, (PermissionDenied, Http404)):
        return Response(
            {"detail": str(exc) or "Not permitted."}, status=403 if isinstance(exc, PermissionDenied) else 404
        )
    return drf_handler(exc, context)

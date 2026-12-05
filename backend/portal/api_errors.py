from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler


def exception_handler(exc, context):
    if isinstance(exc, ValidationError):
        return Response({"detail": exc.messages}, status=400)
    if isinstance(exc, (PermissionDenied, Http404)):
        return Response(
            {"detail": str(exc) or "Not permitted."}, status=403 if isinstance(exc, PermissionDenied) else 404
        )
    return drf_handler(exc, context)

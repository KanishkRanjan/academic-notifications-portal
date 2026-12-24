from collections import Counter
from threading import Lock

from django.conf import settings
from django.http import JsonResponse


class PrivateCacheMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not request.path.startswith("/api/public/") or request.user.is_authenticated:
            response["Cache-Control"] = "private, no-store"
            response["Vary"] = "Cookie"
        return response


class MessageSizeMiddleware:
    """Refuse a message that is too large, or that does not say how large it is, before reading it."""

    # A large message keeps a thread waiting for as long as its sender takes. Of the 12 threads of a
    # worker (deploy/backend.Dockerfile), some always stay free for everybody else.
    AT_A_TIME, EACH = 8, 3

    def __init__(self, get_response):
        self.get_response = get_response
        self.arriving, self.lock = Counter(), Lock()

    def __call__(self, request):
        if request.META.get("HTTP_TRANSFER_ENCODING"):
            return JsonResponse({"detail": "Say how large the message is."}, status=411)
        try:
            size = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            return JsonResponse({"detail": "Invalid message size."}, status=400)
        if size <= settings.MESSAGE_LIMITS["visitor"]:
            return self.get_response(request)
        if size > self.limit(request):
            return JsonResponse({"detail": "This is too large to send."}, status=413)
        person = request.user.pk
        with self.lock:
            if self.arriving.total() >= self.AT_A_TIME or self.arriving[person] >= self.EACH:
                return JsonResponse({"detail": "Many files are arriving. Try again in a moment."}, status=503)
            self.arriving[person] += 1
        try:
            return self.get_response(request)
        finally:
            with self.lock:
                self.arriving[person] -= 1
                self.arriving += Counter()  # forgets everybody who has finished

    def limit(self, request):
        if not request.user.is_authenticated:
            return settings.MESSAGE_LIMITS["visitor"]
        files = request.content_type == "multipart/form-data"
        return settings.MESSAGE_LIMITS["files" if files else "signed_in"]

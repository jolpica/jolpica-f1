from typing import Any

from django.urls import URLPattern, URLResolver, include, path
from rest_framework import routers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.urlpatterns import format_suffix_patterns

from .formats import JSON_FORMAT, JSON_SUFFIX, PathFormatAPIView
from .views import core as core_views
from .views import laps, results, schedules


class F1AlphaRootView(PathFormatAPIView, routers.APIRootView):
    """Lists the f1/alpha endpoints."""

    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # Always link to the .json endpoints, whichever format this page is rendered in.
        return super().get(request, *args, **{**kwargs, "format": JSON_FORMAT})


class CustomRouter(routers.DefaultRouter):
    APIRootView = F1AlphaRootView
    # The root view is routed in urlpatterns below so its JSON lives at alpha.json, not alpha/.json
    include_root_view = False
    include_format_suffixes = False

    def get_urls(self) -> list[URLPattern | URLResolver]:
        # Each route `.../` gets a `....json` twin; PathFormatContentNegotiation picks the format from it.
        return format_suffix_patterns(super().get_urls(), allowed=[JSON_FORMAT])


router = CustomRouter()
router.register(r"schedules", schedules.SeasonScheduleViewSet, basename="schedules")
router.register(r"results", results.ResultsView, basename="results")
router.register(r"laps", laps.LapsView, basename="laps")


# Core table-mapped endpoints
router.register(r"core/seasons", core_views.SeasonViewSet, basename="core-seasons")
router.register(r"core/rounds", core_views.RoundViewSet, basename="core-rounds")
router.register(r"core/circuits", core_views.CircuitViewSet, basename="core-circuits")
router.register(r"core/drivers", core_views.DriverViewSet, basename="core-drivers")
router.register(r"core/teams", core_views.TeamViewSet, basename="core-teams")
router.register(r"core/sessions", core_views.SessionViewSet, basename="core-sessions")
router.register(r"core/session-entries", core_views.SessionEntryViewSet, basename="core-session-entries")
router.register(r"core/laps", core_views.LapViewSet, basename="core-laps")
router.register(r"core/pit-stops", core_views.PitStopViewSet, basename="core-pit-stops")

root_view = router.get_api_root_view()

urlpatterns = [
    # Django reverses same-named patterns last-first, so reverse("alpha-root") without a format gives alpha/
    path(f"alpha{JSON_SUFFIX}", root_view, {"format": JSON_FORMAT}, name="alpha-root"),
    path("alpha/", root_view, name="alpha-root"),
    path("alpha/", include(router.urls)),
]

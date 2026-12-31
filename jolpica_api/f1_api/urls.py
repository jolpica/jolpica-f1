from django.urls import URLPattern, URLResolver, include, path
from rest_framework import routers
from rest_framework.urlpatterns import format_suffix_patterns

from .formats import HTML_FORMAT, HTML_SUFFIX, PathFormatAPIView
from .views import core as core_views
from .views import laps, results, schedules


class F1AlphaRootView(PathFormatAPIView, routers.APIRootView):
    """Lists the f1/alpha endpoints."""


class CustomRouter(routers.DefaultRouter):
    APIRootView = F1AlphaRootView
    # The root view is routed in urlpatterns below, at `alpha` and `alpha.html`
    include_root_view = False
    include_format_suffixes = False

    def __init__(self) -> None:
        # JSON lives at `.../2026`, with no trailing slash
        super().__init__(trailing_slash=False)

    def get_urls(self) -> list[URLPattern | URLResolver]:
        # Each route gets a `....html` twin; PathFormatContentNegotiation picks the format from it.
        return format_suffix_patterns(super().get_urls(), allowed=[HTML_FORMAT])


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
    # Django reverses same-named patterns last-first, so reverse("alpha-root") without a format gives alpha
    path(f"alpha{HTML_SUFFIX}", root_view, {"format": HTML_FORMAT}, name="alpha-root"),
    path("alpha", root_view, name="alpha-root"),
    path("alpha/", include(router.urls)),
]

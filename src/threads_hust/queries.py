from __future__ import annotations

import json
import re
from typing import Any

# Provider flags sent by the threads.com web client for logged-out GraphQL calls.
PROVIDER_VALUES: dict[str, bool] = {
    "BarcelonaCanSeeSponsoredContent": False,
    "BarcelonaGenAIRepliesEnabled": False,
    "BarcelonaHasBestOfThreads": False,
    "BarcelonaHasCommunities": True,
    "BarcelonaHasCommunitiesOrLoggedOut": True,
    "BarcelonaHasCommunityBobbleheads": False,
    "BarcelonaHasCommunityEmojiUpdateCard": True,
    "BarcelonaHasCommunityEntityCard": False,
    "BarcelonaHasCommunityGreenDot": False,
    "BarcelonaHasCommunityNoteWriteEntrypoint": False,
    "BarcelonaHasCommunityPermalinkPivots": False,
    "BarcelonaHasCommunityTopContributors": False,
    "BarcelonaHasCommunityTrendingBadging": False,
    "BarcelonaHasCustomLikesConsumption": False,
    "BarcelonaHasDearAlgoConsumption": True,
    "BarcelonaHasDearAlgoWebProduction": False,
    "BarcelonaHasEventBadge": False,
    "BarcelonaHasGameScoreShare": True,
    "BarcelonaHasGhostPostEmojiActivation": False,
    "BarcelonaHasGhostPostProduction": False,
    "BarcelonaHasInsightsPermalinkCTA": False,
    "BarcelonaHasInsightsPermalinkUFI": False,
    "BarcelonaHasInsightsProfileM2": False,
    "BarcelonaHasMessaging": False,
    "BarcelonaHasMetaAiContentAttachments": False,
    "BarcelonaHasMusic": True,
    "BarcelonaHasNewsletterLinkPreview": False,
    "BarcelonaHasNewspaperLinkStyle": False,
    "BarcelonaHasPermalinkIndentation": False,
    "BarcelonaHasPodcastTranscriptConsumption": True,
    "BarcelonaHasPodcastV2Consumption": True,
    "BarcelonaHasPodcastV2Production": False,
    "BarcelonaHasPostAuthorNotifControls": False,
    "BarcelonaHasPrivateRepliesDeprecation": False,
    "BarcelonaHasProfileSelfReplyContext": False,
    "BarcelonaHasPublicViewCountCard": True,
    "BarcelonaHasSERPHeader": False,
    "BarcelonaHasScorecardCommunity": False,
    "BarcelonaHasSportTeamAllegianceCard": False,
    "BarcelonaHasUnseenReplies": False,
    "BarcelonaHasViewerReplied": True,
    "BarcelonaHasWebFavicons": False,
    "BarcelonaIsCrawler": False,
    "BarcelonaIsInternalUser": False,
    "BarcelonaIsLoggedIn": False,
    "BarcelonaIsLoggedOut": True,
    "BarcelonaIsSearchDiscoveryEnabled": False,
    "BarcelonaMessagesHasLiveChatMessaging": False,
    "BarcelonaMessagingHasMetaAIBot": False,
    "BarcelonaOptionalCookiesEnabled": True,
    "BarcelonaShouldFetchPostAuthorFullName": False,
    "BarcelonaShouldFulfillLightboxQuery": True,
    "BarcelonaShouldShowFediverseM075Features": False,
    "BarcelonaShouldShowFediverseM1Features": False,
}

_FEED_AND_TAB_PROVIDERS: list[str] = [
    "BarcelonaIsLoggedIn",
    "BarcelonaShouldFetchPostAuthorFullName",
    "BarcelonaHasDearAlgoConsumption",
    "BarcelonaHasMetaAiContentAttachments",
    "BarcelonaMessagesHasLiveChatMessaging",
    "BarcelonaHasEventBadge",
    "BarcelonaHasBestOfThreads",
    "BarcelonaMessagingHasMetaAIBot",
    "BarcelonaGenAIRepliesEnabled",
    "BarcelonaIsSearchDiscoveryEnabled",
    "BarcelonaHasCommunities",
    "BarcelonaHasGameScoreShare",
    "BarcelonaHasPublicViewCountCard",
    "BarcelonaHasCommunityEmojiUpdateCard",
    "BarcelonaHasCommunityEntityCard",
    "BarcelonaHasScorecardCommunity",
    "BarcelonaHasSportTeamAllegianceCard",
    "BarcelonaHasNewspaperLinkStyle",
    "BarcelonaHasMessaging",
    "BarcelonaHasPodcastV2Consumption",
    "BarcelonaHasPodcastTranscriptConsumption",
    "BarcelonaOptionalCookiesEnabled",
    "BarcelonaShouldFulfillLightboxQuery",
    "BarcelonaCanSeeSponsoredContent",
    "BarcelonaHasWebFavicons",
    "BarcelonaIsCrawler",
    "BarcelonaHasDearAlgoWebProduction",
    "BarcelonaHasCommunityTopContributors",
    "BarcelonaHasUnseenReplies",
    "BarcelonaHasCustomLikesConsumption",
    "BarcelonaHasViewerReplied",
    "BarcelonaHasPrivateRepliesDeprecation",
    "BarcelonaHasGhostPostEmojiActivation",
    "BarcelonaHasGhostPostProduction",
    "BarcelonaHasNewsletterLinkPreview",
    "BarcelonaShouldShowFediverseM075Features",
    "BarcelonaIsInternalUser",
]

DEFAULT_QUERIES: dict[str, dict[str, Any]] = {
    "BarcelonaLoggedOutFeedContainerQuery": {
        "doc_id": "28900249139591551",
        "root": "xdt_threads_logged_out_feed",
        "providers": list(_FEED_AND_TAB_PROVIDERS),
    },
    "BarcelonaLoggedOutFeedPaginationQuery": {
        "doc_id": "28236232232721599",
        "root": "xdt_threads_logged_out_feed",
        "providers": list(_FEED_AND_TAB_PROVIDERS),
    },
    "BarcelonaSearchResultsRefetchableQuery": {
        "doc_id": "29139347539016873",
        "root": "xdt_api__v1__text_feed__search_results__connection_v2",
        "providers": [
            "BarcelonaHasCommunitiesOrLoggedOut",
            "BarcelonaHasCommunityGreenDot",
            "BarcelonaHasSERPHeader",
            "BarcelonaHasCommunityBobbleheads",
            "BarcelonaHasCommunityTrendingBadging",
            *_FEED_AND_TAB_PROVIDERS,
        ],
    },
    "BarcelonaUsernameHovercardImplDirectQuery": {
        "doc_id": "28550444331289839",
        "root": "xdt_text_app_user_by_username",
        "providers": [
            "BarcelonaIsInternalUser",
            "BarcelonaIsLoggedIn",
            "BarcelonaHasMessaging",
            "BarcelonaMessagesHasLiveChatMessaging",
            "BarcelonaShouldShowFediverseM1Features",
            "BarcelonaHasEventBadge",
        ],
    },
    "BarcelonaProfileThreadsTabRefetchableDirectQuery": {
        "doc_id": "28825073703790160",
        "root": "xdt_api__v1__text_feed__user_id__profile__connection",
        "providers": [
            "BarcelonaHasProfileSelfReplyContext",
            *_FEED_AND_TAB_PROVIDERS,
        ],
    },
    "BarcelonaProfileRepliesTabRefetchableDirectQuery": {
        "doc_id": "28676141965330013",
        "root": "xdt_api__v1__text_feed__user_id__profile__replies__connection",
        "providers": [
            "BarcelonaHasProfileSelfReplyContext",
            *_FEED_AND_TAB_PROVIDERS,
        ],
    },
    "BarcelonaProfileRepostsTabRefetchableDirectQuery": {
        "doc_id": "28772613052381725",
        "root": "xdt_api__v1__text_feed__user_id__profile__reposts__connection",
        "providers": [
            "BarcelonaHasProfileSelfReplyContext",
            *_FEED_AND_TAB_PROVIDERS,
        ],
    },
    "BarcelonaProfileMediaTabRefetchableDirectQuery": {
        "doc_id": "29965387339717034",
        "root": "xdt_api__v1__text_feed__user_id__profile__media__connection",
        "providers": [
            "BarcelonaHasProfileSelfReplyContext",
            *_FEED_AND_TAB_PROVIDERS,
        ],
    },
    "BarcelonaSearchUserResultsQuery": {
        "doc_id": "28490786430575854",
        "root": "xdt_api__v1__users__search_connection",
        "providers": [
            "BarcelonaIsInternalUser",
            "BarcelonaIsLoggedIn",
            "BarcelonaIsCrawler",
        ],
    },
    "BarcelonaLoggedOutRelatedPostsQuery": {
        "doc_id": "28824985107095024",
        "root": "xdt_text_app_related_posts",
        "providers": [
            "BarcelonaHasPermalinkIndentation",
            "BarcelonaShouldShowFediverseM1Features",
            "BarcelonaHasPodcastV2Production",
            "BarcelonaHasCommunityPermalinkPivots",
            "BarcelonaHasInsightsPermalinkUFI",
            *_FEED_AND_TAB_PROVIDERS,
        ],
    },
    "BarcelonaPostPageTargetQuery": {
        "doc_id": "28881847464743900",
        "root": "xdt_text_app_viewer",
        "providers": [
            "BarcelonaHasCommunityPermalinkPivots",
            "BarcelonaHasPodcastV2Production",
            "BarcelonaHasInsightsPermalinkUFI",
            *_FEED_AND_TAB_PROVIDERS,
        ],
    },
}

_OP_RE = re.compile(
    r'__d\("([A-Za-z0-9_]+)_threadsRelayOperation",\[\],\(function\([^)]*\)\{[^}]*exports="(\d+)"'
)
_GRAPHQL_MODULE_RE = re.compile(
    r'__d\("([A-Za-z0-9_]+)\.threads\.graphql",\[([^\]]*)\]'
)
_PROVIDER_DEP_RE = re.compile(r'"([A-Za-z0-9_]+)\.relayprovider"')


def build_variables(
    query_name: str,
    queries: dict[str, dict[str, Any]] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Build GraphQL variables with every required Relay provider flag included."""
    registry = queries or DEFAULT_QUERIES
    query_spec = registry[query_name]
    variables = dict(kwargs)
    seen: set[str] = set()
    for provider in query_spec["providers"]:
        if provider in seen:
            continue
        seen.add(provider)
        variables[f"__relay_internal__pv__{provider}relayprovider"] = bool(
            PROVIDER_VALUES.get(provider, False)
        )
    return variables


def parse_queries_from_js_bundle(js_text: str) -> dict[str, dict[str, Any]]:
    """Extract live doc_ids and Relay provider lists from a threads.com JS bundle."""
    ops = dict(_OP_RE.findall(js_text))
    if not ops:
        return {}
    discovered: dict[str, dict[str, Any]] = {}
    for name, deps_raw in _GRAPHQL_MODULE_RE.findall(js_text):
        if name not in ops:
            continue
        providers = list(dict.fromkeys(_PROVIDER_DEP_RE.findall(deps_raw)))
        discovered[name] = {
            "doc_id": ops[name],
            "root": "",
            "providers": providers,
        }
    for name, doc_id in ops.items():
        if name not in discovered:
            discovered[name] = {"doc_id": doc_id, "root": "", "providers": []}
    return discovered


def clone_default_queries() -> dict[str, dict[str, Any]]:
    return json.loads(json.dumps(DEFAULT_QUERIES))

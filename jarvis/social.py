"""Social media helpers.

Jarvis drafts the post, copies it to your clipboard and opens the composer already
logged in in your browser. You review and press "Post" yourself — this works with
personal accounts and doesn't break Instagram/X/LinkedIn rules about bots.
"""
import urllib.parse
import webbrowser

import pyperclip

PROFILE_URLS = {
    "instagram": "https://www.instagram.com/{u}",
    "twitter": "https://x.com/{u}",
    "x": "https://x.com/{u}",
    "linkedin": "https://www.linkedin.com/in/{u}",
}
HOME_URLS = {
    "instagram": "https://www.instagram.com/",
    "twitter": "https://x.com/home", "x": "https://x.com/home",
    "linkedin": "https://www.linkedin.com/feed/",
}
NOTIFY_URLS = {
    "instagram": "https://www.instagram.com/direct/inbox/",
    "twitter": "https://x.com/notifications", "x": "https://x.com/notifications",
    "linkedin": "https://www.linkedin.com/notifications/",
}


def open_social(platform: str, page: str, usernames: dict) -> str:
    platform = platform.lower()
    if platform not in HOME_URLS:
        return f"Unknown platform {platform}."
    if page == "profile":
        user = usernames.get("twitter" if platform == "x" else platform)
        url = PROFILE_URLS[platform].format(u=user) if user else HOME_URLS[platform]
    elif page in ("notifications", "messages"):
        url = NOTIFY_URLS[platform]
    else:
        url = HOME_URLS[platform]
    webbrowser.open(url)
    return f"Opened {platform} {page}."


def draft_post(platform: str, text: str) -> str:
    platform = platform.lower()
    pyperclip.copy(text)
    if platform in ("twitter", "x"):
        webbrowser.open("https://x.com/intent/post?text=" + urllib.parse.quote(text))
        return "Opened X with the post pre-filled. User must press Post. Also copied to clipboard."
    if platform == "linkedin":
        webbrowser.open("https://www.linkedin.com/feed/?shareActive=true&text=" + urllib.parse.quote(text))
        return "Opened LinkedIn composer; text pre-filled and copied to clipboard (paste with Ctrl+V if empty)."
    if platform == "instagram":
        webbrowser.open("https://www.instagram.com/")
        return "Caption copied to clipboard and Instagram opened. User picks a photo, pastes caption, posts."
    return f"Unknown platform {platform}."

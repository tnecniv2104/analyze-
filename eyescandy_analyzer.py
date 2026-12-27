
import requests
import csv
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

# ==========================================
# EYESCANDY MEDIA ANALYZER
# ==========================================

HANDLE = "eyescandy.bsky.social"
BASE_URL = "https://public.api.bsky.app/xrpc"

PAGE_SIZE = 100
TOP_COUNT = 25
SLEEP_SECONDS = 0.3
MAX_RETRIES = 5

TIMEZONE = ZoneInfo("Europe/Amsterdam")

session = requests.Session()


# ==========================================
# API REQUEST
# ==========================================

def api_get(endpoint, params):

    url = f"{BASE_URL}/{endpoint}"

    for attempt in range(MAX_RETRIES):

        try:
            response = session.get(
                url,
                params=params,
                timeout=45
            )

            if response.status_code == 429:
                wait = int(
                    response.headers.get("Retry-After", 10)
                )
                print(f"Rate limited. Waiting {wait}s...")
                time.sleep(wait)
                continue

            response.raise_for_status()
            return response.json()

        except requests.RequestException as error:

            if attempt == MAX_RETRIES - 1:
                raise

            print(f"Request error: {error}")
            time.sleep(3 * (attempt + 1))

    raise RuntimeError("API request failed.")


# ==========================================
# ACCOUNT
# ==========================================

def resolve_account():

    result = api_get(
        "com.atproto.identity.resolveHandle",
        {"handle": HANDLE}
    )

    return result["did"]


# ==========================================
# MEDIA TYPE
# ==========================================

def get_media_type(record):

    embed = record.get("embed", {})
    embed_type = embed.get("$type", "")

    if embed_type == "app.bsky.embed.images":
        return "Photo"

    if embed_type == "app.bsky.embed.video":
        return "Video"

    return None


# ==========================================
# ORIGINAL MEDIA FILTER
# ==========================================

def is_original_media_post(item, did):

    post = item.get("post", {})
    record = post.get("record", {})

    # Only posts authored by EyesCandy
    if post.get("author", {}).get("did") != did:
        return False

    # Skip reposts
    if item.get("reason"):
        return False

    # Skip replies
    if record.get("reply"):
        return False

    # Skip quote posts
    embed_type = record.get(
        "embed", {}
    ).get("$type", "")

    if embed_type in (
        "app.bsky.embed.record",
        "app.bsky.embed.recordWithMedia"
    ):
        return False

    # Only actual image and video posts
    media_type = get_media_type(record)

    if not media_type:
        return False

    return True


# ==========================================
# SCAN OWN MEDIA ONLY
# ==========================================

def scan_posts(did):

    posts = []
    cursor = None
    seen_cursors = set()
    seen_uris = set()

    pages = 0
    scanned = 0

    print("\nStarting EyesCandy media scan...\n")
    print("Filter: posts_with_media")
    print("Only original photos and videos\n")

    while True:

        params = {
            "actor": did,
            "filter": "posts_with_media",
            "limit": PAGE_SIZE
        }

        if cursor:
            params["cursor"] = cursor

        data = api_get(
            "app.bsky.feed.getAuthorFeed",
            params
        )

        feed = data.get("feed", [])

        pages += 1
        scanned += len(feed)

        for item in feed:

            if not is_original_media_post(item, did):
                continue

            post = item["post"]
            record = post["record"]

            uri = post.get("uri")

            if not uri or uri in seen_uris:
                continue

            seen_uris.add(uri)

            created_at = record.get("createdAt")

            if not created_at:
                continue

            try:
                date = datetime.fromisoformat(
                    created_at.replace("Z", "+00:00")
                )
            except ValueError:
                continue

            likes = int(post.get("likeCount", 0) or 0)
            reposts = int(post.get("repostCount", 0) or 0)
            replies = int(post.get("replyCount", 0) or 0)
            quotes = int(post.get("quoteCount", 0) or 0)

            rkey = uri.split("/")[-1]

            posts.append({
                "date": date.isoformat(),
                "date_local": date.astimezone(
                    TIMEZONE
                ).strftime("%d-%m-%Y %H:%M:%S"),
                "media_type": get_media_type(record),
                "likes": likes,
                "reposts": reposts,
                "replies": replies,
                "quotes": quotes,
                "combined_score": likes + reposts,
                "text": record.get(
                    "text", ""
                ).replace("\n", " "),
                "uri": uri,
                "cid": post.get("cid", ""),
                "url": (
                    f"https://bsky.app/profile/"
                    f"{HANDLE}/post/{rkey}"
                )
            })

        print(
            f"Page {pages} | "
            f"Media entries: {scanned} | "
            f"Own media posts: {len(posts)}"
        )

        next_cursor = data.get("cursor")

        if not next_cursor:
            break

        if next_cursor in seen_cursors:
            print("Repeated cursor detected. Stopping.")
            break

        seen_cursors.add(next_cursor)
        cursor = next_cursor

        time.sleep(SLEEP_SECONDS)

    return posts, scanned, pages


# ==========================================
# EXPORT CSV
# ==========================================

def export_csv(filename, posts):

    fields = [
        "rank",
        "date",
        "date_local",
        "media_type",
        "likes",
        "reposts",
        "combined_score",
        "replies",
        "quotes",
        "text",
        "url",
        "uri",
        "cid"
    ]

    with open(
        filename,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fields
        )

        writer.writeheader()

        for rank, post in enumerate(posts, 1):

            writer.writerow({
                "rank": rank,
                **post
            })


# ==========================================
# EXPORT JSON
# ==========================================

def export_json(filename, posts):

    output = {
        "account": HANDLE,
        "analysis": "Original photos and videos only",
        "ranking": "likes + reposts",
        "generated_at": datetime.now(
            TIMEZONE
        ).isoformat(),
        "total_media_posts": len(posts),
        "posts": [
            {
                "rank": rank,
                **post
            }
            for rank, post in enumerate(posts, 1)
        ]
    }

    with open(
        filename,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            output,
            file,
            indent=2,
            ensure_ascii=False
        )


# ==========================================
# TEXT REPORT
# ==========================================

def export_report(
    filename,
    first_post,
    best_likes,
    best_reposts,
    top25,
    total_posts,
    scanned,
    pages
):

    with open(
        filename,
        "w",
        encoding="utf-8"
    ) as file:

        def write_post(title, post):

            file.write(f"\n{title}\n")
            file.write("-" * 50 + "\n")
            file.write(
                f"Date: {post['date_local']}\n"
            )
            file.write(
                f"Media: {post['media_type']}\n"
            )
            file.write(
                f"Likes: {post['likes']}\n"
            )
            file.write(
                f"Reposts: {post['reposts']}\n"
            )
            file.write(
                f"Combined: {post['combined_score']}\n"
            )
            file.write(
                f"Text: {post['text'][:500]}\n"
            )
            file.write(
                f"URL: {post['url']}\n"
            )
            file.write(
                f"URI: {post['uri']}\n"
            )

        file.write("=" * 60 + "\n")
        file.write("EYESCANDY MEDIA ANALYSIS REPORT\n")
        file.write("=" * 60 + "\n")

        file.write(f"Account: {HANDLE}\n")
        file.write("Filter: Original photos and videos\n")
        file.write(f"Total media entries: {scanned}\n")
        file.write(f"Pages scanned: {pages}\n")
        file.write(f"Original media posts: {total_posts}\n")

        write_post("FIRST ORIGINAL MEDIA POST", first_post)
        write_post("MOST LIKED MEDIA POST", best_likes)
        write_post("MOST REPOSTED MEDIA POST", best_reposts)

        file.write("\n\nTOP 25 - COMBINED PERFORMANCE\n")
        file.write("=" * 60 + "\n")

        for rank, post in enumerate(top25, 1):

            file.write(
                f"\n#{rank} | "
                f"Score: {post['combined_score']} | "
                f"Likes: {post['likes']} | "
                f"Reposts: {post['reposts']}\n"
            )

            file.write(f"Date: {post['date_local']}\n")
            file.write(f"Media: {post['media_type']}\n")
            file.write(f"Text: {post['text'][:250]}\n")
            file.write(f"URL: {post['url']}\n")
            file.write(f"URI: {post['uri']}\n")


# ==========================================
# MAIN
# ==========================================

def main():

    print("=" * 60)
    print("EYESCANDY MEDIA ANALYZER")
    print("=" * 60)

    print(f"\nAccount: {HANDLE}")

    did = resolve_account()

    print(f"DID: {did}")

    posts, scanned, pages = scan_posts(did)

    if not posts:
        print("\nNo original media posts found.")
        return

    # Oldest original media post
    first_post = min(
        posts,
        key=lambda p: p["date"]
    )

    # Best individual posts
    best_likes = max(
        posts,
        key=lambda p: p["likes"]
    )

    best_reposts = max(
        posts,
        key=lambda p: p["reposts"]
    )

    # Top 25 combined performance
    top25 = sorted(
        posts,
        key=lambda p: (
            p["combined_score"],
            p["likes"],
            p["reposts"]
        ),
        reverse=True
    )[:TOP_COUNT]

    # Export all results
    export_csv(
        "eyescandy_top25.csv",
        top25
    )

    export_json(
        "eyescandy_top25.json",
        top25
    )

    export_report(
        "eyescandy_analysis.txt",
        first_post,
        best_likes,
        best_reposts,
        top25,
        len(posts),
        scanned,
        pages
    )

    # Console output
    print("\n" + "=" * 60)
    print("FIRST ORIGINAL MEDIA POST")
    print("=" * 60)

    print(first_post["date_local"])
    print(first_post["url"])

    print("\n" + "=" * 60)
    print("MOST LIKED MEDIA POST")
    print("=" * 60)

    print(f"Likes: {best_likes['likes']}")
    print(f"Reposts: {best_likes['reposts']}")
    print(best_likes["url"])

    print("\n" + "=" * 60)
    print("MOST REPOSTED MEDIA POST")
    print("=" * 60)

    print(f"Reposts: {best_reposts['reposts']}")
    print(f"Likes: {best_reposts['likes']}")
    print(best_reposts["url"])

    print("\n" + "=" * 60)
    print("TOP 25 - COMBINED")
    print("=" * 60)

    for rank, post in enumerate(top25, 1):

        print(
            f"\n#{rank} | "
            f"Score: {post['combined_score']} | "
            f"Likes: {post['likes']} | "
            f"Reposts: {post['reposts']}"
        )

        print(f"Media: {post['media_type']}")
        print(post["url"])

    print("\n" + "=" * 60)
    print("ANALYSIS COMPLETED")
    print("=" * 60)

    print(f"Original media posts: {len(posts)}")
    print(f"Media entries received: {scanned}")
    print(f"Pages: {pages}")

    print("\nFiles created:")
    print("- eyescandy_analysis.txt")
    print("- eyescandy_top25.csv")
    print("- eyescandy_top25.json")


if __name__ == "__main__":
    main()

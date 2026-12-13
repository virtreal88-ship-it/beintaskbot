"""Opt-in, unmounted owner presentation of signed and historical observations.

This module does not furnish moderation proof; historic identities are never
written into the signed journal. Continuation cursors are local, versioned
keysets, never provider tokens or a promise of complete provider data.
"""
from tenant_linear_policy import TenantLinearError
from tenant_zernio_comment_recovery_store import TABLE, _key
from tenant_zernio_comments import _revision
from tenant_zernio_dialog_read import _cursor, _deny, _id, _key as page_key, _limit, _time

FLAG = "ZERNIO_TIKTOK_COMMENT_RECOVERY_VIEW_ENABLED"
_SIGNED = "tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s"
_HISTORY = _SIGNED + " AND incarnation=%s::uuid"
_COVERAGE = {"coverage":"observed_only","sync_complete":False,"read_only":True}


def enabled(env):
    return env.get(FLAG)=="1"


def ready(cur):
    """Externally applied, atomic recovery migration; never create on GET."""
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready",(TABLE,))
    return bool((cur.fetchone() or {}).get("ready") is True)


def _authorized(cur, profile, source, account, incarnation, fresh_scope, allow_history, authorize_key):
    if allow_history is not True:
        return _deny()
    key=authorize_key(cur,profile,fresh_scope)
    if key[1:]!=(source,account,incarnation):
        return _deny()
    return key


def _view_revision(key,*area):
    # Never reuse mutation/legacy revisions, even if a signed row overlaps.
    return _revision(key[:3],key[3],"recovery-view-v1",*area)


def posts(cur,profile,source,account,incarnation,*,before=None,limit=30,fresh_scope=None,
          allow_history=False, authorize_key=_key):
    """Merge only exact current-generation recovery pages into permitted posts."""
    key=_authorized(cur,profile,source,account,incarnation,fresh_scope,allow_history,authorize_key)
    limit=_limit(limit)
    revision=_view_revision(key,"posts")
    params=() if before is None else _cursor(before,revision)
    clause="" if before is None else "WHERE (sort_at, video)<(%s,%s)"
    # Recovery pages are bounded per collection, scoped by the primary key
    # to this generation and discovery only. Signed rows keep precedence.
    cur.execute(f"""WITH observations AS (
        SELECT platform_post_id AS video,first_seen_at AS stamp,true AS signed,NULL::text AS title,NULL::text AS permalink
          FROM saas_zernio_tiktok_posts WHERE {_SIGNED}
        UNION ALL
        SELECT item->>'video_id',r.observed_at,false,nullif(item->>'title',''),nullif(item->>'permalink','')
          FROM {TABLE} r CROSS JOIN LATERAL jsonb_array_elements(r.observations) item
          WHERE {_HISTORY} AND video_key='' AND parent_key=''
    ), unified AS (
        SELECT video,min(stamp) AS sort_at,bool_or(signed) AS signed,
               (array_agg(title ORDER BY stamp DESC,title) FILTER (WHERE title IS NOT NULL))[1] AS title,
               (array_agg(permalink ORDER BY stamp DESC,permalink) FILTER (WHERE permalink IS NOT NULL))[1] AS permalink
          FROM observations GROUP BY video
    )
    SELECT video,sort_at,signed,title,permalink FROM unified {clause}
        ORDER BY sort_at DESC,video DESC LIMIT %s""",(*key[:3],*key,*params,limit+1))
    seen=cur.fetchall()
    last=seen[limit-1] if len(seen)>limit else None
    return {**_COVERAGE,"posts":[{"video":row["video"],"observed_at":_time(row["sort_at"]),
                      "source_revision":_view_revision(key,"post",row["video"]),
                      "historical_only":not row["signed"],**({"title":row["title"]} if row["title"] else {}),
                      **({"permalink":row["permalink"]} if row["permalink"] else {})} for row in seen[:limit]],
            "next_before":page_key(revision,last["sort_at"],last["video"]) if last else None}


def _exists(cur,key,post,parent):
    if parent is None:
        cur.execute(f"""SELECT 1 FROM saas_zernio_tiktok_posts WHERE {_SIGNED} AND platform_post_id=%s
             UNION ALL SELECT 1 FROM {TABLE} WHERE {_HISTORY} AND video_key='' AND parent_key=''
                AND observations @> jsonb_build_array(jsonb_build_object('video_id',%s::text)) LIMIT 1""",
                (*key[:3],post,*key,post))
    else:
        # The comment must belong to this exact post. Knowing its ID in a
        # different post, collection epoch or tenant cannot prove branch access.
        cur.execute(f"""SELECT 1 FROM saas_zernio_tiktok_comments
                        WHERE {_SIGNED} AND platform_post_id=%s AND platform_comment_id=%s
             UNION ALL SELECT 1 FROM {TABLE} WHERE {_HISTORY} AND video_key=%s
                AND observations @> jsonb_build_array(jsonb_build_object('comment_id',%s::text)) LIMIT 1""",
                (*key[:3],post,parent,*key,post,parent))
    if not cur.fetchone():
        return _deny()


def comments(cur,profile,source,account,incarnation,post,*,parent=None,after=None,limit=40,
             fresh_scope=None,expected_revision=None,allow_history=False, authorize_key=_key):
    key=_authorized(cur,profile,source,account,incarnation,fresh_scope,allow_history,authorize_key)
    post=_id(post)
    parent=_id(parent) if parent is not None else None
    post_revision=_view_revision(key,"post",post)
    if expected_revision is not None and expected_revision!=post_revision:
        raise TenantLinearError("external_route_changed",409)
    _exists(cur,key,post,parent)
    revision=_view_revision(key,"page",post,parent)
    limit=_limit(limit)
    params=() if after is None else _cursor(after,revision)
    clause="" if after is None else "WHERE (sort_at,comment_id)>(%s,%s)"
    # Search the bounded matching branch pages only. DISTINCT resolves
    # overlaps between authored/native scans. Keep the earliest candidate's
    # ordering timestamp when refreshing cached body; late signed data wins
    # on body, display timestamp, ownership and exact canonical parent.
    cur.execute(f"""WITH scanned AS (
        SELECT item->>'comment_id' AS comment_id,item->>'body' AS body,
               (item->>'created_at')::timestamptz AS created_at,r.observed_at,r.collection,r.page,
               coalesce((item->>'image_observed')::boolean,false) AS image_observed
          FROM {TABLE} r CROSS JOIN LATERAL jsonb_array_elements(r.observations) item
         WHERE {_HISTORY} AND video_key=%s AND parent_key=%s
    ), history AS (
        SELECT DISTINCT ON (comment_id) comment_id,body,created_at,image_observed,
               first_value(created_at) OVER arrival AS initial_at,
               first_value(observed_at) OVER arrival AS initial_seen
          FROM scanned WINDOW arrival AS (PARTITION BY comment_id ORDER BY observed_at,collection,page)
         ORDER BY comment_id, observed_at DESC,collection DESC,page DESC
    ), combined AS (
        SELECT s.platform_comment_id AS comment_id,s.body,s.created_at,s.own,s.ad,true AS signed,
               false AS image_observed,
               CASE WHEN h.initial_seen<s.first_observed_at THEN h.initial_at ELSE s.created_at END AS sort_at
          FROM saas_zernio_tiktok_comments s
          LEFT JOIN history h ON h.comment_id=s.platform_comment_id
         WHERE s.tenant_id=%s::uuid AND s.source_id=%s::uuid AND s.account_id=%s
           AND s.platform_post_id=%s AND s.parent_comment_id IS NOT DISTINCT FROM %s::text
        UNION ALL
        SELECT h.comment_id,h.body,h.created_at,NULL::boolean,false,false,h.image_observed,h.initial_at
          FROM history h WHERE NOT EXISTS (
            SELECT 1 FROM saas_zernio_tiktok_comments canonical
               WHERE canonical.tenant_id=%s::uuid AND canonical.source_id=%s::uuid
                 AND canonical.account_id=%s AND canonical.platform_post_id=%s
                 AND canonical.platform_comment_id=h.comment_id)
    )
    SELECT * FROM combined {clause} ORDER BY sort_at,comment_id LIMIT %s""",
                (*key,post,parent or "",*key[:3],post,parent,*key[:3],post,*params,limit+1))
    seen=cur.fetchall()
    last=seen[limit-1] if len(seen)>limit else None
    return {**_COVERAGE,"video":post,"parent":parent,"source_revision":post_revision,
            "comments":[{"comment":row["comment_id"],"parent":parent,"text":row["body"],
                         "created_at":_time(row["created_at"]),"own":row["own"],"ad":row["ad"],
                         "historical_only":not row["signed"],"can_reply":False,
                         "image_observed":row["image_observed"],
                         "source_revision":_view_revision(key,"comment",post,parent,row["comment_id"])}
                        for row in seen[:limit]],
            "next_after":page_key(revision,last["sort_at"],last["comment_id"]) if last else None}

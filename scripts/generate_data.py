#!/usr/bin/env python3
"""Seeded synthetic data generator for the Skill Exchange Platform
(BBF 302E, team Our Skills Are Based).

The same seed always produces exactly the same data. Run from the project root.

Examples
  python scripts/generate_data.py                  # the 50 user set AND the 1,000,000 message set
  python scripts/generate_data.py --scale small    # only the 50 user set
  python scripts/generate_data.py --scale large    # only the 100,000 message set
  python scripts/generate_data.py --scale large --load   # straight into MySQL, using the DB_* settings

Where the files go
  small (50 users)   data/*.csv, data/manifest.json, sql/seed/*.sql, sql/seed_complete.sql
  medium, large, xlarge   generated/seed_<scale>.sql   (Git ignores this folder: the xlarge file is 134 MB)
  --out FILE writes one SQL file to FILE instead.

Scales (one per order of magnitude of messages, for the NFR-02 data size vs query time tests):
  small   50 users,      1,500 messages   (Milestone 2, Section 7; the default seed and the demo)
  medium  1,000 users,   10,000 messages
  large   5,000 users,   100,000 messages
  xlarge  10,000 users,  1,000,000 messages

Every seeded account has the password  SkillsDemo2026!  (stored as a bcrypt hash).
"""
import argparse
import csv
import json
import os
from pathlib import Path
import base64
import hashlib
import math
import random
import re
import sys
import time
from bisect import bisect_right
from datetime import datetime, timedelta
from itertools import accumulate

from faker import Faker
from unidecode import unidecode

import templates as T

DEMO_PASSWORD = 'SkillsDemo2026!'
# bcrypt (cost 12) of DEMO_PASSWORD, computed once so the output is reproducible
DEMO_PASSWORD_HASH = '$2b$12$ymekfnWpg7tfKA9t8cte6O0ip8561A.KHsbNfoPTwMuXpdznMDcIG'

SCALES = {
    'small': dict(users=50, admins=2, demos=3, pending=3, banned=2, deleted=2, skills=15, listings=160,
                  conversations=110, messages=1500, requests=180, reviews=180, consents=120, tokens=35,
                  reports=60, conv_report_share=0.3),
    'medium': dict(users=1000, admins=4, demos=3, pending=40, banned=15, deleted=30, skills=100, listings=4000,
                   conversations=1000, messages=10000, requests=800, reviews=800, consents=500, tokens=2000,
                   reports=100, conv_report_share=0.4),
    'large': dict(users=5000, admins=10, demos=3, pending=200, banned=75, deleted=150, skills=200, listings=20000,
                  conversations=10000, messages=100000, requests=8000, reviews=8000, consents=5000, tokens=10000,
                  reports=500, conv_report_share=0.4),
    'xlarge': dict(users=10000, admins=20, demos=3, pending=400, banned=150, deleted=300, skills=200, listings=40000,
                   conversations=50000, messages=1000000, requests=30000, reviews=30000, consents=20000,
                   tokens=20000, reports=2000, conv_report_share=0.4),
}
REQUEST_STATUS_MIX = [('COMPLETED', 0.56), ('ACCEPTED', 0.10), ('REJECTED', 0.14), ('CANCELED', 0.08), ('PENDING', 0.12)]
LOCALES = [('tr_TR', 34), ('en_US', 12), ('az_AZ', 10), ('de_DE', 8), ('en_GB', 6), ('fr_FR', 5), ('es_ES', 5),
           ('it_IT', 4), ('nl_NL', 3), ('pl_PL', 3), ('pt_BR', 4), ('id_ID', 6)]
EMAIL_DOMAINS = ['example.com', 'example.org', 'example.net', 'mail.example.com', 'student.example.org']
SETTINGS = [
    ('rating_weight', '0.3500', 'Weight of average rating in search and popularity scores'),
    ('exchange_weight', '0.2500', 'Weight of completed exchanges in the popularity score'),
    ('skill_match_weight', '0.2500', 'Weight of mutual skill match in recommendations'),
    ('activity_weight', '0.1500', 'Weight of recent activity in search and popularity scores'),
    ('search_limit', '20.0000', 'Number of search results per page'),
    ('recommendation_limit', '10.0000', 'Number of recommended users shown'),
]
MIN, HOUR, DAY = 60, 3600, 86400
BASE = datetime(2000, 1, 1)
FIELD_RE = re.compile(r'\{(\w+)\}')


# ------------------------------------------------------------------ helpers
def to_dt(s):
    return None if s is None else BASE + timedelta(seconds=int(s))


def to_s(d):
    return int((d - BASE).total_seconds())


class Picker:
    """Weighted random choice with a prebuilt cumulative table (fast for repeated picks)."""

    def __init__(self, items, weights):
        self.items = list(items)
        self.cum = list(accumulate(weights))
        self.total = self.cum[-1] if self.cum else 0.0

    def pick(self, rng):
        i = bisect_right(self.cum, rng.random() * self.total)
        return self.items[min(i, len(self.items) - 1)]

    def __bool__(self):
        return bool(self.items) and self.total > 0


def weighted(rng, pairs):
    return rng.choices([p[0] for p in pairs], weights=[p[1] for p in pairs])[0]


def render(rng, options, ctx, emoji=0.0, used=None):
    """Pick a template whose placeholders are all available in ctx and fill it.
    Templates in `used` (already said in this conversation) are avoided when possible."""
    t = pick(rng, options, ctx, used, key=lambda o: o)
    if t is None:
        plain = [o for o in options if not FIELD_RE.search(o)]
        t = rng.choice(plain) if plain else 'Okay!'
    return fill(rng, t, ctx, emoji)


def pick(rng, options, ctx, used, key):
    """Random option whose template can be filled from ctx, preferring ones not in `used`."""
    order = rng.sample(range(len(options)), len(options))
    fallback = None
    for i in order:
        t = key(options[i])
        if not all(ctx.get(k) for k in FIELD_RE.findall(t)):
            continue
        if used is None or t not in used:
            if used is not None:
                used.add(t)
            return options[i]
        if fallback is None:
            fallback = options[i]
    return fallback


def fill(rng, t, ctx, emoji=0.0):
    keys = FIELD_RE.findall(t)
    text = t.format(**{k: ctx[k] for k in keys})
    if emoji and rng.random() < emoji and text[-1] in '.!?':
        text += rng.choice(T.EMOJI[5:])
    return text


def slug(s):
    return re.sub(r'[^a-z0-9]', '', unidecode(s).lower())


def join_names(names):
    names = list(dict.fromkeys(names))
    if not names:
        return None
    if len(names) == 1:
        return names[0]
    return ', '.join(names[:-1]) + ' and ' + names[-1]


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


# ------------------------------------------------------------------ generator
class Generator:
    def __init__(self, cfg, seed, now):
        self.cfg = cfg
        self.rng = random.Random(seed)
        Faker.seed(seed)
        self.fakers = {loc: Faker(loc) for loc, _ in LOCALES}
        self.locale_picker = Picker([l for l, _ in LOCALES], [w for _, w in LOCALES])
        self.now = to_s(now)
        self.start = self.now - 365 * DAY
        self.activity = {}

    def act(self, user, t):
        if t is not None and t > self.activity.get(user.uid_key, -1):
            self.activity[user.uid_key] = t

    # -------------------------------------------------------------- users
    def make_users(self):
        cfg, rng = self.cfg, self.rng
        n, n_admin, n_demo = cfg['users'], cfg['admins'], cfg['demos']
        users = []
        for k in range(n):
            loc = self.locale_picker.pick(rng)
            f = self.fakers[loc]
            first, last = f.first_name(), f.last_name()
            u = Obj(first=first, last=last, full_name=f'{first} {last}'[:100], locale=loc, role='USER',
                    status='ACTIVE', uid_key=k, offers=[], learns=[], listings=[], convs=[])
            if k < n_admin:
                u.role, u.kind = 'ADMIN', 'admin'
                u.created = self.start + rng.randint(0, 3 * DAY)
            elif k < n_admin + n_demo:
                u.kind = 'demo'
                u.created = self.start + 4 * DAY + rng.randint(0, 3 * DAY)
            else:
                u.kind = 'regular'
                u.created = self.start + int((self.now - self.start - 6 * HOUR) * (rng.random() ** 1.0))
            users.append(u)

        regular = [u for u in users if u.kind == 'regular']
        old = [u for u in regular if u.created < self.now - 60 * DAY]
        rng.shuffle(old)
        for u in old[:cfg['banned']]:
            u.status = 'BANNED'
        for u in old[cfg['banned']:cfg['banned'] + cfg['deleted']]:
            u.status = 'DELETED'
        rest = [u for u in regular if u.status == 'ACTIVE']
        for u in rng.sample(rest, cfg['pending']):
            u.status = 'PENDING'

        # IDs follow registration order, admins and demo accounts first
        users.sort(key=lambda u: (u.kind != 'admin', u.kind != 'demo', u.created))
        used_names, used_emails = set(), set()
        a_count = d_count = 0
        for i, u in enumerate(users, start=1):
            u.id = i
            if u.kind == 'admin':
                a_count += 1
                u.username, u.email = f'admin{a_count}', f'admin{a_count}@skillexchange.example'
            elif u.kind == 'demo':
                d_count += 1
                u.username, u.email = f'demo{d_count}', f'demo{d_count}@example.com'
            else:
                u.username = self._username(u, used_names)
                u.email = self._email(u, used_emails)
            used_names.add(u.username)
            used_emails.add(u.email)
            if u.status == 'PENDING':
                u.verified = u.end = u.deleted_at = None
                u.weight = 0
                continue
            u.verified = min(u.created + 60 + min(int(rng.expovariate(1 / (3 * HOUR))), 22 * HOUR),
                             self.now - rng.randint(MIN, HOUR))
            if u.status == 'ACTIVE':
                u.end = self.now
            else:
                span = self.now - u.verified
                u.end = u.verified + max(int(span * rng.uniform(0.35, 0.95)), 25 * DAY)
                u.end = min(u.end, self.now - DAY)
            u.deleted_at = u.end if u.status == 'DELETED' else None
            u.weight = 12.0 if u.kind == 'demo' else (0 if u.kind == 'admin' else min(rng.paretovariate(1.4), 25.0))
            u.win_start = u.verified + 2 * DAY
        self.users = users
        self.used_emails = used_emails
        self.admins = [u for u in users if u.role == 'ADMIN']
        self.social = [u for u in users if u.role == 'USER' and u.status != 'PENDING'
                       and u.end - u.win_start >= 2 * DAY]

    def _username(self, u, used):
        rng = self.rng
        a, b = slug(u.first) or 'user', slug(u.last) or 'skill'
        base = rng.choice([f'{a}{b}', f'{a}_{b}', f'{a}.{b}', f'{a}{b[0]}', f'{a[0]}{b}', f'{a}_{b[:3]}'])[:40]
        name = base if rng.random() < 0.5 else f'{base}{rng.randint(1, 99)}'
        while name in used:
            name = f'{base}{rng.randint(1, 9999)}'
        return name

    def _email(self, u, used):
        rng = self.rng
        a, b = slug(u.first) or 'user', slug(u.last) or 'skill'
        local = rng.choice([f'{a}.{b}', f'{a}{b}', f'{a}_{b}', f'{a[0]}{b}', f'{a}.{b}{rng.randint(1, 99)}'])[:60]
        email = f'{local}@{rng.choice(EMAIL_DOMAINS)}'
        while email in used:
            email = f'{local}{rng.randint(1, 9999)}@{rng.choice(EMAIL_DOMAINS)}'
        return email

    def fresh_email(self, u):
        e = self._email(u, self.used_emails)
        self.used_emails.add(e)
        return e

    # -------------------------------------------------------------- skills and listings
    def make_skills(self):
        rng = self.rng
        catalog = T.SKILLS[:self.cfg['skills']]
        self.skills = []
        for i, (name, cat, boost) in enumerate(catalog, start=1):
            desc = rng.choice(T.SKILL_DESCRIPTIONS[cat]).format(s=name) if rng.random() < 0.85 else None
            active = not (i > 15 and rng.random() < 0.02)
            self.skills.append(Obj(id=i, name=name, category=cat, description=desc, active=active,
                                   weight=boost * rng.uniform(0.7, 1.3)))
        self.skill_picker = Picker(self.skills, [s.weight if s.active else s.weight * 0.2 for s in self.skills])

    def make_listings(self):
        cfg, rng = self.cfg, self.rng
        social = self.social
        total = cfg['listings']
        cap = min(16, 2 * len(self.skills) - 1)
        count = {u.id: 1 for u in social}
        picker = Picker(social, [u.weight ** 0.6 for u in social])
        left, guard = total - len(social), 0
        while left > 0 and guard < total * 50:
            guard += 1
            u = picker.pick(rng)
            if count[u.id] < cap:
                count[u.id] += 1
                left -= 1
        listings = []
        for u in social:
            taken = set()
            for j in range(count[u.id]):
                stype = 'OFFER' if (rng.random() < (0.9 if j == 0 else 0.5)) else 'LEARN'
                for _ in range(30):
                    s = self.skill_picker.pick(rng)
                    if (s.id, stype) not in taken and (s.id, 'LEARN' if stype == 'OFFER' else 'OFFER') not in taken:
                        break
                else:
                    continue
                taken.add((s.id, stype))
                created = min(u.verified + rng.randint(5 * MIN, 2 * DAY - HOUR), u.end - HOUR)
                if stype == 'OFFER':
                    prof = weighted(rng, [('ADVANCED', 0.42), ('INTERMEDIATE', 0.48), ('BEGINNER', 0.10)])
                    pool = T.LISTING_OFFER
                else:
                    prof = weighted(rng, [(None, 0.35), ('BEGINNER', 0.5), ('INTERMEDIATE', 0.15)])
                    pool = T.LISTING_LEARN
                desc = rng.choice(pool).format(s=s.name, years=rng.randint(2, 12)) if rng.random() < 0.7 else None
                active = u.status != 'DELETED' and rng.random() > 0.03
                ls = Obj(owner=u, skill=s, type=stype, proficiency=prof, description=desc, created=created,
                         active=active)
                listings.append(ls)
                u.listings.append(ls)
                (u.offers if stype == 'OFFER' else u.learns).append(ls)
                self.act(u, created)
        listings.sort(key=lambda l: l.created)
        for i, ls in enumerate(listings, start=1):
            ls.id = i
        self.listings = listings
        by_skill = {}
        for ls in listings:
            if ls.type == 'OFFER':
                by_skill.setdefault(ls.skill.id, []).append(ls)
        self.offer_pickers = {sid: Picker(lst, [l.owner.weight for l in lst]) for sid, lst in by_skill.items()}

    # -------------------------------------------------------------- conversations
    def make_conversations(self):
        cfg, rng = self.cfg, self.rng
        target = cfg['conversations']
        user_picker = Picker(self.social, [u.weight for u in self.social])
        pairs, convs, attempts = set(), [], 0
        while len(convs) < target and attempts < target * 200:
            attempts += 1
            a = user_picker.pick(rng)
            if a.learns and rng.random() < 0.75:
                skill = rng.choice(a.learns).skill
            else:
                skill = self.skill_picker.pick(rng)
            op = self.offer_pickers.get(skill.id)
            init = None
            if op and rng.random() < 0.92:
                ls = op.pick(rng)
                b = ls.owner
                if rng.random() < 0.85:
                    init = ls
            else:
                b = user_picker.pick(rng)
            if b is a:
                continue
            key = (min(a.id, b.id), max(a.id, b.id))
            if key in pairs:
                continue
            ws, we = max(a.win_start, b.win_start), min(a.end, b.end)
            if we - ws < 2 * DAY:
                continue
            pairs.add(key)
            c = Obj(initiator=a, responder=b, init=init, ws=ws, we=we, wanted=skill, requests=[],
                    story='chat', actor=None, items=None)
            convs.append(c)
            a.convs.append(c)
            b.convs.append(c)
        if len(convs) < target:
            print(f'warning: only {len(convs)} conversations could be created', file=sys.stderr)
        self.convs = convs

    def assign_storylines(self):
        cfg, rng = self.cfg, self.rng
        convs = self.convs
        n_bad = round(cfg['reports'] * cfg['conv_report_share'])
        bad = []
        for u in self.users:
            if u.status == 'BANNED' and u.convs:
                c = rng.choice(u.convs)
                if c.story == 'chat':
                    c.story, c.actor = 'bad', u
                    bad.append(c)
        pool = [c for c in convs if c.story == 'chat']
        rng.shuffle(pool)
        for c in pool[:max(0, n_bad - len(bad))]:
            c.story = 'bad'
            c.actor = rng.choice([c.initiator, c.responder])
            bad.append(c)
        for c in bad:
            c.bad_type = rng.choice(list(T.BAD))
            c.victim = c.responder if c.actor is c.initiator else c.initiator
        rest = [c for c in convs if c.story == 'chat']
        for c in rest:
            if rng.random() < 0.12:
                c.story = 'ghost'
        eligible = [c for c in convs if c.story == 'chat' and c.initiator.offers and c.responder.offers]
        total = cfg['requests']
        n1 = min(len(eligible), round(total / 1.3))
        chosen = rng.sample(eligible, n1)
        per = {id(c): 1 for c in chosen}
        left, guard = total - n1, 0
        while left > 0 and guard < total * 100:
            guard += 1
            c = rng.choice(chosen)
            if per[id(c)] < 4:
                per[id(c)] += 1
                left -= 1
        for c in chosen:
            c.story = 'exchange'
            statuses = [weighted(rng, REQUEST_STATUS_MIX) for _ in range(per[id(c)])]
            closed = [s for s in statuses if s in ('COMPLETED', 'REJECTED', 'CANCELED')]
            opened = [s for s in statuses if s in ('ACCEPTED', 'PENDING')]
            closed += ['COMPLETED'] * max(0, len(opened) - 1)
            rng.shuffle(closed)
            for s in closed + opened[:1]:
                c.requests.append(self._make_request(c, s))
        self.requests = [r for c in convs for r in c.requests]
        self._assign_consents()

    def _make_request(self, c, status):
        rng = self.rng
        a, b = c.initiator, c.responder
        rq, rc = (a, b) if rng.random() < 0.65 else (b, a)
        rq_learn = {l.skill.id for l in rq.learns}
        rc_learn = {l.skill.id for l in rc.learns}
        match = [l for l in rq.offers if l.skill.id in rc_learn]
        rq_listing = rng.choice(match) if match and rng.random() < 0.8 else rng.choice(rq.offers)
        if c.init is not None and c.init.owner is rc and rng.random() < 0.8:
            rc_listing = c.init
        else:
            match = [l for l in rc.offers if l.skill.id in rq_learn]
            rc_listing = rng.choice(match) if match and rng.random() < 0.8 else rng.choice(rc.offers)
        note = rng.choice(T.REQUEST_NOTES) if rng.random() < 0.5 else None
        return Obj(conv=c, requester=rq, recipient=rc, rq_listing=rq_listing, rc_listing=rc_listing, status=status,
                   note=note, consents=[], created=None, responded=None, completed=None)

    def _assign_consents(self):
        rng = self.rng
        eligible = [r for r in self.requests if r.status in ('ACCEPTED', 'COMPLETED')]
        k = min(self.cfg['consents'], 2 * len(eligible))
        both = min(len(eligible), int(k * 0.7 / 2))
        one = k - 2 * both
        if both + one > len(eligible):
            both = k - len(eligible)
            one = k - 2 * both
        rng.shuffle(eligible)
        for r in eligible[:both]:
            for u in (r.requester, r.recipient):
                r.consents.append(Obj(user=u, revoke=rng.random() < 0.15))
        for r in eligible[both:both + one]:
            r.consents.append(Obj(user=rng.choice([r.requester, r.recipient]), revoke=rng.random() < 0.12))

    # -------------------------------------------------------------- message plans
    @staticmethod
    def M(role, pool, gap=None, optional=False, event=None, part=None, link=None):
        return dict(role=role, pool=pool, gap=gap, optional=optional, event=event, part=part, link=link)

    def P(self, q, pool, gap=None, optional=False, reply=True):
        """A prompt from role q and, if reply, the matching answer from the other person."""
        link = {}
        a = 'R' if q == 'I' else 'I'
        out = [self.M(q, pool, gap=gap, optional=optional, part='Q', link=link)]
        if reply:
            out.append(self.M(a, pool, optional=optional, part='A', link=link))
        return out

    def plan(self, c):
        """Core items of a conversation plus filler slots: list of dicts and ('slot', name, share)."""
        rng, M = self.rng, self.M
        I, R = 'I', 'R'
        if c.story == 'ghost':
            items = self.P(I, 'GREET_QA', reply=False)
            for _ in range(rng.randint(0, 2)):
                items.append(M(I, 'GHOST', gap='days'))
            return items
        items = self.P(I, 'GREET_QA')
        if c.initiator.offers and rng.random() < 0.7:
            items.append(M(I, 'OFFER_BACK'))
            items.append(M(R, 'OFFER_BACK_REPLY'))
        if rng.random() < 0.4:
            items += self.P(rng.choice([I, R]), 'EXPERIENCE_QA', optional=True)
        if c.story == 'bad':
            items.append(('slot', 'pre', 1.0))
            actor = I if c.actor is c.initiator else R
            victim = R if actor == I else I
            for j in range(rng.randint(2, 4)):
                items.append(M(actor, 'BAD', gap='later' if j == 0 else None))
            items.append(M(victim, 'VICTIM'))
            return items
        if c.story == 'chat':
            if rng.random() < 0.5:
                items += self.P(rng.choice([I, R]), 'FORMAT_QA', optional=True)
            items.append(('slot', 'pre', 1.0))
            return items
        # exchange storyline
        items.append(('slot', 'pre', 0.3))
        n_open = sum(1 for r in c.requests if r.status in ('ACCEPTED', 'COMPLETED'))
        for r in c.requests:
            q = I if r.requester is c.initiator else R
            p = R if q == I else I
            items.append(M(q, 'PROPOSE', gap='later', event=('created', r)))
            if r.status == 'PENDING':
                if rng.random() < 0.5:
                    items.append(M(q, 'PENDING_NUDGE', gap='days', optional=True))
                continue
            if r.status == 'CANCELED':
                items.append(M(q, 'CANCEL', gap='later'))
                items.append(M(p, 'CANCEL_REPLY', optional=True))
                continue
            if r.status == 'REJECTED':
                items.append(M(p, 'REJECT', event=('responded', r)))
                items.append(M(q, 'REJECT_REPLY', optional=True))
                continue
            items.append(M(p, 'ACCEPT', event=('responded', r)))
            items += self.P(rng.choice([I, R]), 'KICKOFF_QA', optional=True)
            for cons in r.consents:
                role = I if cons.user is c.initiator else R
                if rng.random() < 0.6:
                    items.append(M(role, 'CONSENT', gap='later', optional=True, event=('consent', r, cons)))
                else:
                    items.append(dict(role=None, pool=None, gap='later', optional=False, event=('consent', r, cons)))
            items.append(('slot', f'lesson', 0.6 / max(1, n_open)))
            if r.status == 'COMPLETED':
                items.append(M(rng.choice([I, R]), 'COMPLETE', gap='days', event=('completed', r)))
                if rng.random() < 0.5:
                    items.append(M(rng.choice([I, R]), 'WRAPUP', optional=True))
            for cons in r.consents:
                if cons.revoke:
                    role = I if cons.user is c.initiator else R
                    if rng.random() < 0.5:
                        items.append(M(role, 'REVOKE', gap='days', event=('revoke', r, cons)))
                    else:
                        items.append(dict(role=None, pool=None, gap='days', optional=False, event=('revoke', r, cons)))
        if c.requests and c.requests[-1].status in ('ACCEPTED', 'COMPLETED'):
            items.append(('slot', 'post', 0.1))      # no small talk after a rejection, cancellation or open request
        return items

    @staticmethod
    def core_count(items):
        return sum(1 for it in items if isinstance(it, dict) and it['role'] is not None)

    def build_messages(self):
        cfg, rng = self.cfg, self.rng
        for c in self.convs:
            c.items = self.plan(c)
        core = sum(self.core_count(c.items) for c in self.convs)
        target = cfg['messages']
        # trim optional messages if the core plan is already too long
        if core > target:
            opts = []
            for c in self.convs:
                groups = {}
                for i, it in enumerate(c.items):
                    if isinstance(it, dict) and it['optional'] and it['role'] is not None:
                        key = id(it['link']) if it['link'] is not None else ('one', i)
                        groups.setdefault(key, []).append(i)
                opts += [(c, idx) for idx in groups.values()]
            rng.shuffle(opts)
            drop, removed = {}, 0
            for c, idx in opts:
                if removed >= core - target:
                    break
                drop.setdefault(id(c), set()).update(idx)
                removed += len(idx)
            for c in self.convs:
                d = drop.get(id(c))
                if d:
                    c.items = [it if i not in d else (dict(it, role=None, pool=None) if it['event'] else None)
                               for i, it in enumerate(c.items)]
                    c.items = [it for it in c.items if it is not None]
            core = sum(self.core_count(c.items) for c in self.convs)
        filler = target - core
        if filler < 0:
            sys.exit(f'error: plan needs {core} messages but only {target} requested')
        # dropping a pair can overshoot by one: give that message back as filler
        factor = {'exchange': 1.5, 'chat': 1.0, 'bad': 0.3, 'ghost': 0.0}
        weights = []
        for c in self.convs:
            w = factor[c.story] * (c.initiator.weight * c.responder.weight) ** 0.35 * rng.lognormvariate(0, 0.5)
            if c.story == 'exchange':
                w *= 1 + 0.4 * sum(1 for r in c.requests if r.status in ('ACCEPTED', 'COMPLETED'))
            weights.append(w)
        tot = sum(weights) or 1
        raw = [filler * w / tot for w in weights]
        alloc = [int(x) for x in raw]
        rest = filler - sum(alloc)
        order = sorted(range(len(raw)), key=lambda i: raw[i] - alloc[i], reverse=True)
        for i in order[:rest]:
            alloc[i] += 1
        self.messages = []
        for c, f in zip(self.convs, alloc):
            self._realize(c, f)
        self.messages.sort(key=lambda m: (m.sent, m.seq))
        for i, m in enumerate(self.messages, start=1):
            m.id = i

    def _expand_slots(self, c, n_filler):
        """Replace filler slots with messages. Questions and proposals come with their answer."""
        rng = self.rng
        slots = [it for it in c.items if isinstance(it, tuple)]
        total_share = sum(s[2] for s in slots) or 1
        counts = [int(n_filler * s[2] / total_share) for s in slots]
        for i in range(n_filler - sum(counts)):
            counts[i % len(counts)] += 1 if slots else 0
        units = {
            'pre': [('SMALLTALK_QA', 0.27), ('EXPERIENCE_QA', 0.25), ('FORMAT_QA', 0.3), ('ACK', 0.13), ('LATE_QA', 0.05)],
            'lesson': [('LESSON_QA', 0.5), ('SCHEDULE_QA', 0.25), ('LESSON', 0.15), ('SMALLTALK_QA', 0.07),
                       ('LATE_QA', 0.03)],
            'post': [('WRAPUP_QA', 0.8), ('WRAPUP', 0.2)],
        }
        single = {'pre': 'ACK', 'lesson': 'LESSON', 'post': 'WRAPUP'}
        out, si = [], 0
        for it in c.items:
            if not isinstance(it, tuple):
                out.append(it)
                continue
            name, n = it[1], counts[si]
            si += 1
            j = 0
            while j < n:
                pool = weighted(rng, units[name])
                paired = pool.endswith('_QA')
                if paired and n - j < 2:
                    pool, paired = single[name], False
                if name == 'lesson':
                    gap = 'days' if (j == 0 or rng.random() < 0.3) else None
                elif name == 'post':
                    gap = 'later' if j == 0 else None
                else:
                    gap = 'later' if rng.random() < 0.12 else None
                if pool == 'LATE_QA':
                    gap = 'later'
                if paired:
                    link = {}
                    out.append(self.M('filler', pool, gap=gap, optional=True, part='Q', link=link))
                    out.append(self.M('answer', pool, optional=True, part='A', link=link))
                    j += 2
                else:
                    out.append(self.M('answer' if pool == 'ACK' else 'filler', pool, gap=gap, optional=True))
                    j += 1
        return out

    def _realize(self, c, n_filler):
        rng = self.rng
        items = self._expand_slots(c, n_filler)
        people = {'I': c.initiator, 'R': c.responder}
        # resolve filler senders: mostly alternate
        last = None
        for it in items:
            if it['role'] == 'filler':
                if last is None:
                    it['role'] = 'I'
                else:
                    it['role'] = ('R' if last == 'I' else 'I') if rng.random() < 0.75 else last
            elif it['role'] == 'answer':
                it['role'] = 'R' if last == 'I' else 'I'
            if it['role'] in ('I', 'R'):
                last = it['role']
        # relative timeline
        offsets, t, prev = [], 0, None
        for idx, it in enumerate(items):
            if idx == 0:
                offsets.append(0)
                prev = it['role']
                continue
            g = it['gap']
            if g == 'days':
                d = rng.randint(2 * DAY, 9 * DAY)
            elif g == 'later':
                d = rng.randint(3 * HOUR, 3 * DAY)
            elif it['role'] is None:
                d = rng.randint(2 * MIN, 6 * HOUR)
            elif it['role'] == prev:
                d = rng.randint(10, 4 * MIN)
            else:
                d = min(int(rng.lognormvariate(math.log(20 * MIN), 1.2)), 2 * DAY) + 15
            t += d
            offsets.append(t)
            if it['role'] is not None:
                prev = it['role']
        window = c.we - c.ws - 2 * HOUR
        gaps = [0] + [offsets[i] - offsets[i - 1] for i in range(1, len(offsets))]
        if offsets[-1] > window * 0.8:
            f = window * 0.8 / offsets[-1]
            gaps = [max(5, int(x * f)) if i else 0 for i, x in enumerate(gaps)]
        span = sum(gaps)
        t0 = c.ws + HOUR + int(max(0, window - int(span * 1.15)) * rng.random() ** 2.5)
        times = self._awake(t0, gaps)
        if times[-1] > c.we - HOUR:
            times = [t0 + sum(gaps[:i + 1]) for i in range(len(gaps))]
            if times[-1] > c.we - HOUR:
                f = (c.we - HOUR - t0) / max(1, times[-1] - t0)
                times, last_t = [], t0 - 5
                acc = 0
                for x in gaps:
                    acc += x
                    v = max(t0 + int(acc * f), last_t + 1)
                    times.append(v)
                    last_t = v
        c.created = times[0]
        # texts and events
        a, b = c.initiator, c.responder
        conv_msgs, used = [], set()
        cur_req = c.requests[0] if c.requests else None
        for it, ts in zip(items, times):
            ev = it['event']
            if ev:
                kind, r = ev[0], ev[1]
                cur_req = r
                if kind == 'created':
                    r.created = ts
                elif kind == 'responded':
                    r.responded = ts
                elif kind == 'completed':
                    r.completed = ts
                elif kind == 'consent':
                    ev[2].consented = ts
                    self.act(ev[2].user, ts)
                elif kind == 'revoke':
                    ev[2].revoked = ts
                    self.act(ev[2].user, ts)
            if it['role'] is None:
                continue
            sender = people[it['role']]
            other = b if sender is a else a
            ctx = self._ctx(c, sender, other, cur_req)
            if it['pool'] == 'BAD':
                text = render(rng, T.BAD[c.bad_type], ctx, used=used)
            elif it['pool'] == 'VICTIM':
                text = render(rng, T.VICTIM[c.bad_type], ctx, used=used)
            elif it['part'] == 'Q':
                entry = pick(rng, getattr(T, it['pool']), ctx, used, key=lambda e: e[0])
                it['link']['entry'] = entry
                text = fill(rng, entry[0], ctx, emoji=0.12)
            elif it['part'] == 'A':
                entry = it['link'].get('entry')
                text = render(rng, entry[1], ctx, emoji=0.12, used=used) if entry else render(rng, T.ACK, ctx, used=used)
            else:
                text = render(rng, getattr(T, it['pool']), ctx, emoji=0.12, used=used)
            if rng.random() < 0.06 and len(text) > 1 and text[0].isupper() and not text.startswith('I '):
                text = text[0].lower() + text[1:]
            m = Obj(conv=c, sender=sender, text=text, sent=ts, read=None, seq=len(self.messages) + len(conv_msgs))
            conv_msgs.append(m)
            self.act(sender, ts)
        # read receipts: read before the other person's next message, otherwise maybe later
        for i, m in enumerate(conv_msgs):
            reader = b if m.sender is a else a
            nxt = next((x.sent for x in conv_msgs[i + 1:] if x.sender is reader), None)
            if nxt is not None and nxt > m.sent:
                m.read = m.sent + rng.randint(0, nxt - m.sent)
            else:
                limit = min(reader.end, self.now)
                p = 0.5 if self.now - m.sent < 3 * DAY else 0.85
                if limit - m.sent > 2 * MIN and rng.random() < p:
                    m.read = m.sent + rng.randint(MIN, min(2 * DAY, limit - m.sent))
            if m.read is not None:
                self.act(reader, m.read)
        c.last_msg = conv_msgs[-1].sent
        self.messages.extend(conv_msgs)

    def _awake(self, t0, gaps):
        """Add the gaps one by one; a message that would land between 01:00 and 07:30 moves to the morning."""
        times, t = [], t0
        for i, gp in enumerate(gaps):
            t += gp
            sec = (t - 0) % DAY
            if HOUR <= sec < 7 * HOUR + 30 * MIN:
                t += (7 * HOUR + 30 * MIN - sec) + self.rng.randint(0, 5 * HOUR)
            times.append(t)
        return times

    def _ctx(self, c, sender, other, r):
        rng = self.rng
        a = c.initiator
        if r is not None:
            mine = r.rq_listing if r.requester is sender else r.rc_listing
            theirs = r.rc_listing if r.requester is sender else r.rq_listing
            my_skill, their_skill = mine.skill.name, theirs.skill.name
            rq_skill, rc_skill = r.rq_listing.skill.name, r.rc_listing.skill.name
        else:
            wanted = c.init.skill.name if c.init else c.wanted.name
            give = None
            if a.offers:
                give = rng.choice(a.offers).skill.name if not hasattr(c, 'give') else c.give
                c.give = give
            my_skill, their_skill = (give, wanted) if sender is a else (wanted, give)
            rq_skill = rc_skill = None
        day = rng.choice(T.DAYS)
        return dict(you=other.first, me=sender.first, my_skill=my_skill, their_skill=their_skill,
                    rq_skill=rq_skill, rc_skill=rc_skill, day=day, day2=rng.choice([d for d in T.DAYS if d != day]),
                    time=rng.choice(T.TIMES),
                    place=rng.choice(T.PLACES), years=str(rng.randint(2, 12)))

    # -------------------------------------------------------------- after the conversations
    def finish_requests(self):
        for r in self.requests:
            self.act(r.requester, r.created)
            if r.responded:
                self.act(r.recipient, r.responded)
        self.requests.sort(key=lambda r: r.created)
        for i, r in enumerate(self.requests, start=1):
            r.id = i
        self.convs.sort(key=lambda c: c.created)
        for i, c in enumerate(self.convs, start=1):
            c.id = i

    def make_reviews(self):
        rng = self.rng
        quality = {u.id: rng.gauss(0, 1) for u in self.users}
        cands = []
        for r in self.requests:
            if r.status != 'COMPLETED':
                continue
            for reviewer, reviewed, listing in ((r.requester, r.recipient, r.rc_listing),
                                                (r.recipient, r.requester, r.rq_listing)):
                cap = min(reviewer.end, self.now) - MIN
                if cap > r.completed + MIN:
                    cands.append((r, reviewer, reviewed, listing, cap))
        k = min(self.cfg['reviews'], len(cands))
        chosen = rng.sample(cands, k)
        reviews = []
        for r, reviewer, reviewed, listing, cap in chosen:
            t = min(r.completed + MIN + int(rng.lognormvariate(math.log(10 * HOUR), 1.0)), cap)
            q = quality[reviewed.id]
            base = {5: 0.45, 4: 0.30, 3: 0.12, 2: 0.07, 1: 0.06}
            probs = [(s, p * math.exp(0.5 * q * (s - 3))) for s, p in base.items()]
            rating = weighted(rng, probs)
            comment = None
            if rng.random() < 0.8:
                comment = rng.choice(T.REVIEW_COMMENTS[rating]).format(name=reviewed.first, skill=listing.skill.name)
            reviews.append(Obj(req=r, reviewer=reviewer, reviewed=reviewed, rating=rating, comment=comment, created=t))
            self.act(reviewer, t)
        reviews.sort(key=lambda x: x.created)
        for i, x in enumerate(reviews, start=1):
            x.id = i
        self.reviews = reviews

    def make_reports(self):
        cfg, rng = self.cfg, self.rng
        reports = []
        for c in self.convs:
            if c.story != 'bad':
                continue
            cap = min(c.victim.end, self.now) - MIN
            if c.actor.status == 'BANNED':
                cap = min(cap, c.actor.end - MIN)
            t = max(min(c.last_msg + rng.randint(10 * MIN, DAY), cap), c.last_msg)
            reports.append(Obj(reporter=c.victim, reported=c.actor, conv=c, reason=c.bad_type,
                               details=rng.choice(T.REPORT_DETAILS[c.bad_type]) if rng.random() < 0.85 else None,
                               created=t))
        reported_banned = {x.reported.id for x in reports}
        social = self.social
        reporters = Picker(social, [1.0] * len(social))
        trouble = Picker(social, [8.0 if (u.status == 'BANNED' or rng.random() < 0.04) else 1.0 for u in social])
        need = cfg['reports'] - len(reports)
        forced = [u for u in social if u.status == 'BANNED' and u.id not in reported_banned]
        guard = 0
        while need > 0 and guard < 20000:
            guard += 1
            target = forced[-1] if forced else trouble.pick(rng)
            rep = reporters.pick(rng)
            if rep is target:
                continue
            lo = max(rep.win_start, target.win_start)
            hi = min(rep.end, target.end, self.now) - MIN
            if hi - lo < HOUR:
                continue
            if forced:
                forced.pop()
            t = lo + rng.randint(0, hi - lo)
            if target.status == 'BANNED':
                t = min(t, target.end - MIN)
            reason = rng.choice(T.PROFILE_REPORT_REASONS)
            reports.append(Obj(reporter=rep, reported=target, conv=None, reason=reason,
                               details=rng.choice(T.REPORT_DETAILS[reason]) if rng.random() < 0.8 else None,
                               created=t))
            need -= 1
        for x in reports:
            if x.reported.status == 'BANNED' and x.created <= x.reported.end:
                x.status = 'RESOLVED'
            elif self.now - x.created < 14 * DAY:
                x.status = weighted(rng, [('OPEN', 0.55), ('UNDER_REVIEW', 0.25), ('RESOLVED', 0.1), ('DISMISSED', 0.1)])
            else:
                x.status = weighted(rng, [('OPEN', 0.15), ('UNDER_REVIEW', 0.1), ('RESOLVED', 0.4), ('DISMISSED', 0.35)])
            x.handler = None if x.status == 'OPEN' else rng.choice(self.admins)
            self.act(x.reporter, x.created)
        reports.sort(key=lambda x: x.created)
        for i, x in enumerate(reports, start=1):
            x.id = i
        self.reports = reports

    def make_tokens(self):
        cfg, rng = self.cfg, self.rng
        tokens = []

        def add(u, purpose, created, ttl, used=None, pending=None):
            cap = min(u.end, self.now) if u.end else self.now
            if used is not None and used > cap:
                used = None
            created = max(u.created, min(created, cap - MIN))
            if used is not None and not (created <= used < created + ttl):
                used = None
            code = base64.urlsafe_b64encode(rng.getrandbits(256).to_bytes(32, 'big')).decode().rstrip('=')
            tokens.append(Obj(user=u, hash=hashlib.sha256(code.encode()).hexdigest(), purpose=purpose,
                              created=created, expires=created + ttl, used=used, pending=pending))
            if used is not None:
                self.act(u, used)
            return used

        for u in self.users:
            if u.status != 'PENDING':
                continue
            created = u.created
            if rng.random() < 0.25 and self.now - created > 2 * DAY:
                newer = created + rng.randint(HOUR, 20 * HOUR)
                add(u, 'VERIFY_EMAIL', created, DAY, used=newer)
                created = newer
            add(u, 'VERIFY_EMAIL', created, DAY)
        remaining = max(0, cfg['tokens'] - len(tokens))
        verified = [u for u in self.users if u.status != 'PENDING']
        n_change = round(0.12 * remaining)
        n_reset = round(0.33 * remaining)
        n_verify = min(remaining - n_change - n_reset, len(verified))
        n_reset = remaining - n_change - n_verify
        for u in rng.sample(verified, n_verify):
            add(u, 'VERIFY_EMAIL', u.created, DAY, used=u.verified)
        pick = Picker(verified, [1.0 + (u.weight if u.weight else 1.0) ** 0.3 for u in verified])
        for _ in range(n_reset):
            u = pick.pick(rng)
            lo, hi = u.verified + DAY, min(u.end, self.now) - HOUR
            if hi <= lo:
                lo = u.verified + MIN
            created = lo + rng.randint(0, max(0, hi - lo))
            roll = rng.random()
            if u.end == self.now and roll < 0.06:
                add(u, 'RESET_PASSWORD', self.now - rng.randint(2 * MIN, 25 * MIN), 30 * MIN)
            elif roll < 0.75:
                add(u, 'RESET_PASSWORD', created, 30 * MIN, used=created + rng.randint(MIN, 25 * MIN))
            else:
                add(u, 'RESET_PASSWORD', created, 30 * MIN)
        changed = set()
        for _ in range(n_change):
            u = pick.pick(rng)
            lo, hi = u.verified + 3 * DAY, min(u.end, self.now) - DAY
            if hi <= lo:
                lo, hi = u.verified + MIN, max(u.verified + 2 * MIN, min(u.end, self.now) - DAY)
            created = lo + rng.randint(0, max(0, hi - lo))
            new_email = self.fresh_email(u)
            roll = rng.random()
            if u.end == self.now and roll < 0.05:
                add(u, 'CHANGE_EMAIL', self.now - rng.randint(HOUR, 20 * HOUR), DAY, pending=new_email)
            elif (roll < 0.65 and u.id not in changed and u.kind not in ('admin', 'demo')
                  and min(u.end, self.now) - created > 5 * MIN):
                changed.add(u.id)
                room = min(20 * HOUR, min(u.end, self.now) - created - MIN)
                if add(u, 'CHANGE_EMAIL', created, DAY, used=created + rng.randint(2 * MIN, room), pending=new_email):
                    u.email = new_email
            else:
                add(u, 'CHANGE_EMAIL', created, DAY, pending=new_email)
        tokens.sort(key=lambda x: x.created)
        for i, x in enumerate(tokens, start=1):
            x.id = i
        self.tokens = tokens

    def make_profiles(self):
        rng = self.rng
        phones = {
            'tr_TR': lambda: f'+90 5{rng.randint(30, 59)} {rng.randint(100, 999)} {rng.randint(10, 99)} {rng.randint(10, 99)}',
            'az_AZ': lambda: f'+994 {rng.choice([50, 51, 55, 70, 77])} {rng.randint(100, 999)} {rng.randint(10, 99)} {rng.randint(10, 99)}',
            'de_DE': lambda: f'+49 15{rng.randint(1, 9)} {rng.randint(1000000, 9999999)}',
            'en_GB': lambda: f'+44 7{rng.randint(100, 999)} {rng.randint(100000, 999999)}',
            'en_US': lambda: f'+1 {rng.randint(201, 989)} {rng.randint(200, 999)} {rng.randint(1000, 9999)}',
            'fr_FR': lambda: f'+33 6 {rng.randint(10, 99)} {rng.randint(10, 99)} {rng.randint(10, 99)} {rng.randint(10, 99)}',
        }
        generic_cc = {'es_ES': 34, 'it_IT': 39, 'nl_NL': 31, 'pl_PL': 48, 'pt_BR': 55, 'id_ID': 62}
        self.profiles = []
        for u in self.users:
            p = Obj(user=u, bio=None, image=None, cemail=None, phone=None)
            if u.status == 'PENDING':
                p.updated = u.created
            elif u.status == 'DELETED':
                p.updated = u.deleted_at
            else:
                offers = join_names([l.skill.name for l in u.offers[:2]])
                learns = join_names([l.skill.name for l in u.learns[:2]])
                occ = rng.choice(T.OCCUPATIONS)
                ctx = dict(occ=occ, occ_l=occ[0].lower() + occ[1:], city=rng.choice(T.CITIES), offers=offers,
                           learns=learns)
                if rng.random() < 0.85 and (offers or learns):
                    pool = T.BIOS if offers and learns else (T.BIOS_LEARN_ONLY if learns else T.BIOS)
                    p.bio = render(rng, pool, ctx)
                if rng.random() < 0.7:
                    p.image = f'https://images.example.com/avatars/{u.id}.jpg'
                if rng.random() < 0.75:
                    p.cemail = f'{slug(u.first)}.{slug(u.last)}{rng.randint(1, 99)}@example.net'
                if rng.random() < 0.6:
                    gen = phones.get(u.locale)
                    p.phone = gen() if gen else f'+{generic_cc.get(u.locale, 90)} {rng.randint(100000000, 999999999)}'
                p.updated = u.verified + rng.randint(0, max(0, min(u.end, self.now) - u.verified))
                self.act(u, p.updated)
            self.profiles.append(p)

    def finish_users(self):
        rng = self.rng
        for u in self.users:
            if u.status == 'PENDING':
                u.last_active = None
                continue
            seen = self.activity.get(u.uid_key, u.verified)
            if u.kind == 'admin':
                la = self.now - rng.randint(0, 3 * DAY)
            elif u.status == 'ACTIVE':
                la = max(seen, self.now - int(rng.expovariate(1 / (20 * DAY))), u.verified)
            else:
                la = min(u.end, max(seen, u.verified) + rng.randint(0, DAY))
            u.last_active = min(max(la, seen), u.end if u.end else self.now, self.now)

    def run(self):
        steps = [self.make_users, self.make_skills, self.make_listings, self.make_conversations,
                 self.assign_storylines, self.build_messages, self.finish_requests, self.make_reviews,
                 self.make_reports, self.make_tokens, self.make_profiles, self.finish_users]
        for step in steps:
            t = time.time()
            step()
            print(f'  {step.__name__:<20} {time.time() - t:6.1f}s', file=sys.stderr)
        return self

    # -------------------------------------------------------------- rows for each table
    def tables(self):
        d = to_dt
        rows = {}
        rows['User'] = (['user_id', 'email', 'username', 'password_hash', 'full_name', 'role', 'status',
                         'verified_at', 'created_at', 'last_active_at', 'deleted_at'],
                        [(u.id, u.email, u.username, DEMO_PASSWORD_HASH, u.full_name, u.role, u.status, d(u.verified),
                          d(u.created), d(u.last_active), d(u.deleted_at)) for u in self.users])
        rows['UserProfile'] = (['user_id', 'bio', 'profile_image_url', 'contact_email', 'contact_phone', 'updated_at'],
                               [(p.user.id, p.bio, p.image, p.cemail, p.phone, d(p.updated)) for p in self.profiles])
        rows['AuthToken'] = (['token_id', 'user_id', 'token_hash', 'purpose', 'expires_at', 'used_at', 'created_at',
                              'pending_email'],
                             [(t.id, t.user.id, t.hash, t.purpose, d(t.expires), d(t.used), d(t.created), t.pending)
                              for t in self.tokens])
        rows['Skill'] = (['skill_id', 'skill_name', 'category', 'description', 'is_active'],
                         [(s.id, s.name, s.category, s.description, int(s.active)) for s in self.skills])
        rows['UserSkill'] = (['user_skill_id', 'user_id', 'skill_id', 'skill_type', 'proficiency', 'description',
                              'created_at', 'is_active'],
                             [(l.id, l.owner.id, l.skill.id, l.type, l.proficiency, l.description, d(l.created),
                               int(l.active)) for l in self.listings])
        rng = self.rng
        rows['SystemSetting'] = (['setting_key', 'setting_value', 'description', 'updated_by_id', 'updated_at'],
                                 [(k, v, desc, self.admins[i % len(self.admins)].id,
                                   d(self.now - rng.randint(DAY, 60 * DAY))) for i, (k, v, desc) in enumerate(SETTINGS)])
        rows['Conversation'] = (['conversation_id', 'user_low_id', 'user_high_id', 'initiated_from_user_skill_id',
                                 'created_at'],
                                [(c.id, min(c.initiator.id, c.responder.id), max(c.initiator.id, c.responder.id),
                                  c.init.id if c.init else None, d(c.created)) for c in self.convs])
        rows['Message'] = (['message_id', 'conversation_id', 'sender_id', 'message_text', 'sent_at', 'read_at'],
                           [(m.id, m.conv.id, m.sender.id, m.text, d(m.sent), d(m.read)) for m in self.messages])
        # Requester, recipient and conversation follow from the two listings (BCNF), so they are not written.
        rows['ExchangeRequest'] = (['request_id',
                                    'requester_skill_id', 'recipient_skill_id', 'status', 'note', 'created_at',
                                    'responded_at', 'completed_at'],
                                   [(r.id, r.rq_listing.id,
                                     r.rc_listing.id, r.status, r.note, d(r.created), d(r.responded),
                                     d(r.completed)) for r in self.requests])
        consents = []
        for r in self.requests:
            for cons in r.consents:
                consents.append((r.id, cons.user.id, d(cons.consented), d(getattr(cons, 'revoked', None))))
        rows['ExchangeConsent'] = (['request_id', 'user_id', 'consented_at', 'revoked_at'], consents)
        rows['Review'] = (['review_id', 'exchange_request_id', 'reviewer_id', 'reviewed_user_id', 'rating', 'comment',
                           'created_at'],
                          [(x.id, x.req.id, x.reviewer.id, x.reviewed.id, x.rating, x.comment, d(x.created))
                           for x in self.reviews])
        rows['Report'] = (['report_id', 'reporter_id', 'reported_user_id', 'conversation_id', 'reason', 'details',
                           'status', 'handled_by_id', 'created_at'],
                          [(x.id, x.reporter.id, x.reported.id, x.conv.id if x.conv else None, x.reason, x.details,
                            x.status, x.handler.id if x.handler else None, d(x.created)) for x in self.reports])
        return rows


TABLE_ORDER = ['User', 'UserProfile', 'AuthToken', 'Skill', 'UserSkill', 'SystemSetting', 'Conversation', 'Message',
               'ExchangeRequest', 'ExchangeConsent', 'Review', 'Report']


# ------------------------------------------------------------------ output
def sql_literal(v):
    if v is None:
        return 'NULL'
    if isinstance(v, bool):
        return '1' if v else '0'
    if isinstance(v, int):
        return str(v)
    if isinstance(v, datetime):
        return f"'{v:%Y-%m-%d %H:%M:%S}'"
    # Standard SQL quoting: an apostrophe is written as two apostrophes, so every SQL editor reads the
    # strings correctly. Backslashes are still doubled because MySQL treats them as escape characters.
    s = str(v).replace('\\', '\\\\').replace("'", "''")
    return f"'{s}'"


def write_sql(rows, path, header):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(header)
        f.write('SET NAMES utf8mb4;\nSET FOREIGN_KEY_CHECKS = 1;\nSTART TRANSACTION;\n\n')
        for table in TABLE_ORDER:
            cols, data = rows[table]
            f.write(f'-- {table}: {len(data)} rows\n')
            collist = ', '.join(cols)
            for i in range(0, len(data), 500):
                chunk = data[i:i + 500]
                values = ',\n'.join('(' + ', '.join(sql_literal(v) for v in row) + ')' for row in chunk)
                f.write(f'INSERT INTO `{table}` ({collist}) VALUES\n{values};\n')
            f.write('\n')
        f.write('COMMIT;\n')


ROOT = Path(__file__).resolve().parents[1]
REPO_ORDER = ['User', 'AuthToken', 'UserProfile', 'Skill', 'UserSkill', 'Conversation', 'Message',
              'ExchangeRequest', 'ExchangeConsent', 'Review', 'Report', 'SystemSetting']
OWNERS = {
    'User': 'Nigar Hajiyeva', 'AuthToken': 'Nigar Hajiyeva', 'ExchangeConsent': 'Nigar Hajiyeva',
    'UserProfile': 'Emina Mandzukic', 'Review': 'Emina Mandzukic',
    'Skill': 'Rafi Putra Abdurrahman', 'UserSkill': 'Rafi Putra Abdurrahman',
    'Report': 'Sarvar Abdulloev', 'SystemSetting': 'Sarvar Abdulloev',
    'Conversation': 'Anthony Yua Ior', 'Message': 'Anthony Yua Ior', 'ExchangeRequest': 'Anthony Yua Ior',
}


def csv_value(v):
    if v is None:
        return ''
    if isinstance(v, bool):
        return '1' if v else '0'
    if isinstance(v, datetime):
        return f'{v:%Y-%m-%d %H:%M:%S}'
    return v


def export_repo(rows, scale, seed, now):
    """Write the project's layout: data/*.csv, data/manifest.json, sql/seed/NN_Table.sql, sql/seed_complete.sql."""
    data_dir, seed_dir = ROOT / 'data', ROOT / 'sql' / 'seed'
    data_dir.mkdir(exist_ok=True)
    seed_dir.mkdir(parents=True, exist_ok=True)
    parts = []
    for index, table in enumerate(REPO_ORDER, 1):
        cols, data = rows[table]
        with (data_dir / f'{table}.csv').open('w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(cols)
            w.writerows([csv_value(v) for v in row] for row in data)
        sql = f'-- {table}: {len(data)} synthetic rows. Responsible: {OWNERS[table]}\n'
        collist = ', '.join(f'`{c}`' for c in cols)
        for i in range(0, len(data), 500):
            chunk = data[i:i + 500]
            values = ',\n'.join('(' + ', '.join(sql_literal(v) for v in row) + ')' for row in chunk)
            sql += f'INSERT INTO `{table}` ({collist}) VALUES\n{values};\n'
        (seed_dir / f'{index:02}_{table}.sql').write_text(sql, encoding='utf-8')
        parts.append(sql)
    header = ('-- Run in an empty skills_exchange database after creating all tables.\n'
              f'-- Generated by scripts/generate_data.py (scale={scale}, seed={seed}, data ends at {now}).\n'
              'SET NAMES utf8mb4;\nSTART TRANSACTION;\n\n')
    (ROOT / 'sql' / 'seed_complete.sql').write_text(header + '\n'.join(parts) + '\nCOMMIT;\n', encoding='utf-8')
    counts = {t: len(rows[t][1]) for t in REPO_ORDER}
    (data_dir / 'manifest.json').write_text(json.dumps({
        'seed': seed, 'scale': scale, 'data_ends_at': f'{now:%Y-%m-%d %H:%M:%S}',
        'users': counts['User'], 'total_rows': sum(counts.values()), 'row_counts': counts,
    }, indent=2) + '\n', encoding='utf-8')
    print(f'wrote data/*.csv, data/manifest.json, sql/seed/*.sql and sql/seed_complete.sql', file=sys.stderr)


def load_mysql(rows, args):
    import mysql.connector
    conn = mysql.connector.connect(host=args.host, port=args.port, user=args.user, password=args.password,
                                   database=args.database)
    cur = conn.cursor()
    try:
        for table in TABLE_ORDER:
            cols, data = rows[table]
            sql = f"INSERT INTO `{table}` ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
            for i in range(0, len(data), 1000):
                cur.executemany(sql, data[i:i + 1000])
            print(f'  loaded {table:<16} {len(data):>8} rows', file=sys.stderr)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def generate(scale, seed, now):
    print(f'generating scale={scale} seed={seed} now={now}', file=sys.stderr)
    rows = Generator(SCALES[scale], seed, now).run().tables()
    for t in REPO_ORDER:
        print(f'  {t:<16} {len(rows[t][1]):>8}', file=sys.stderr)
    return rows


def write_file(rows, scale, seed, now, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    header = (f'-- Skill Exchange Platform seed data, scale={scale}, seed={seed}, ends at {now}\n'
              f'-- Generated by scripts/generate_data.py. Load into an empty skills_exchange schema.\n')
    write_sql(rows, str(path), header)
    print(f'wrote {path}', file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--scale', choices=sorted(SCALES),
                    help='only this size (default: the 50 user set and the 1,000,000 message set)')
    ap.add_argument('--seed', type=int, default=302)
    ap.add_argument('--now', default='2026-12-07 08:00:00', help='timestamp the data ends at (YYYY-MM-DD HH:MM:SS)')
    ap.add_argument('--out', help='write one SQL file here instead of the default location')
    ap.add_argument('--load', action='store_true', help='insert directly into an empty MySQL schema')
    ap.add_argument('--host', default=os.getenv('DB_HOST', '127.0.0.1'))
    ap.add_argument('--port', type=int, default=int(os.getenv('DB_PORT', '3307')))
    ap.add_argument('--user', default=os.getenv('DB_USER', 'skills_app'))
    ap.add_argument('--password', default=os.getenv('DB_PASSWORD', ''))
    ap.add_argument('--database', default=os.getenv('DB_NAME', 'skills_exchange'))
    args = ap.parse_args()
    now = datetime.strptime(args.now, '%Y-%m-%d %H:%M:%S')
    if (args.out or args.load) and not args.scale:
        ap.error('--out and --load need --scale')

    scales = [args.scale] if args.scale else ['small', 'xlarge']
    for scale in scales:
        rows = generate(scale, args.seed, now)
        if args.load:
            load_mysql(rows, args)
        elif args.out:
            write_file(rows, scale, args.seed, now, args.out)
        elif scale == 'small':
            export_repo(rows, scale, args.seed, now)
        else:
            write_file(rows, scale, args.seed, now, ROOT / 'generated' / f'seed_{scale}.sql')


if __name__ == '__main__':
    main()

// Stands in for signed-in Google and GitHub accounts: answers those app calls inside the page.

export async function stubAccounts(page) {
  await page.ev(`(() => {
    const origFetch = window.fetch.bind(window);
    const pad = (n) => String(n).padStart(2, '0');
    const now = new Date();
    const todayIso = now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate());
    const evsByAcct = {
      'me@example.com': [
        {
          id: 'ev1', title: 'From AI-Generated Code to AI-Powered Reviews; Who’s Checking the AI?', when: 'today 10:00–13:00',
          start: todayIso + 'T10:00:00Z', end: todayIso + 'T13:00:00Z', all_day: false, account: 'me@example.com',
          where: 'https://www.google.com/maps/search/?api=1&query=18.571296399999998%2C73.77463569999999&query_place_id=xyz',
          description: 'Review mocks', guests: ['sam@example.com'], attendees: [{ email: 'sam@example.com', status: 'accepted' }],
        },
        { id: 'evtrip', title: 'Team offsite', start: todayIso, end: new Date(now.getFullYear(), now.getMonth(), now.getDate() + 3).getFullYear() + '-' + pad(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 3).getMonth() + 1) + '-' + pad(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 3).getDate()), all_day: true, account: 'me@example.com' },
        { id: 'ev2a', title: 'TOC', start: todayIso, end: todayIso, all_day: true, account: 'me@example.com' },
        { id: 'ev2b', title: 'DSA', start: todayIso + 'T11:00:00Z', end: todayIso + 'T12:00:00Z', all_day: false, account: 'me@example.com' },
        { id: 'ev2c', title: 'Cloud', start: todayIso + 'T14:00:00Z', end: todayIso + 'T15:00:00Z', all_day: false, account: 'me@example.com' },
        { id: 'ev2d', title: 'PR Review', start: todayIso + 'T16:00:00Z', end: todayIso + 'T17:00:00Z', all_day: false, account: 'me@example.com' },
      ],
      'work@example.com': [
        { id: 'ewk1', title: 'Work Standup', when: 'today 08:30–09:00', start: todayIso + 'T08:30:00Z', end: todayIso + 'T09:00:00Z', all_day: false, account: 'work@example.com' },
      ],
    };
    const mailByAcct = {
      'me@example.com': [
        { id: 'gm1', thread_id: 'tm1', from: 'Friend <f@example.com>', subject: 'Personal Dinner', date: 'Tue, 1 Dec 2026 08:00:00 +0000', ts: 1796112000000, snippet: 'See you tonight', unread: false, account: 'me@example.com' },
      ],
      'work@example.com': [
        { id: 'gw1', thread_id: 'tw1', from: 'Lead <lead@work.com>', subject: 'Combined Inbox Spec', date: 'Tue, 1 Dec 2026 10:00:00 +0000', ts: 1796119200000, snippet: 'Shipped!', unread: true, account: 'work@example.com' },
      ],
    };
    window.__lastMailThreadAcct = '';
    window.fetch = async (url, opts) => {
      const u = String(url);
      if (u === '/api/accounts') {
        return new Response(JSON.stringify({ google: { accounts: [{ email: 'me@example.com', scopes: [] }, { email: 'work@example.com', scopes: [] }] }, github: {}, generic: [] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (u.startsWith('/api/apps/gcal/call/')) {
        const tool = u.split('/').pop();
        const body = JSON.parse(opts?.body || '{}').args || {};
        if (tool === 'week') {
          const accts = body.accounts?.length ? body.accounts : [body.account || 'me@example.com'];
          const merged = accts.flatMap((a) => evsByAcct[a] || []);
          return new Response(JSON.stringify({ result: { events: merged } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'save_event') {
          const acc = body.account || 'me@example.com';
          const created = { id: 'ev2', title: body.title, start: body.start, end: body.end, all_day: !!body.all_day, where: body.where || '', description: body.description || '', guests: body.guests || [], attendees: [], account: acc };
          (evsByAcct[acc] ||= []).push(created);
          return new Response(JSON.stringify({ result: created }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'update_event') {
          const allEvs = [...evsByAcct['me@example.com'], ...evsByAcct['work@example.com']];
          const item = allEvs.find((x) => x.id === body.id) || allEvs[0];
          Object.assign(item, { title: body.title || item.title, where: body.where ?? item.where, description: body.description ?? item.description });
          return new Response(JSON.stringify({ result: item }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
      }
      if (u.startsWith('/api/apps/gmail/call/')) {
        const tool = u.split('/').pop();
        const body = JSON.parse(opts?.body || '{}').args || {};
        const draftMail = { id: 'dm1', thread_id: 'td1', account: 'me@example.com', cc: '', from: 'Me <me@example.com>', to: 'Sam <sam@example.com>', subject: 'Unsent plans', date: 'Tue, 1 Dec 2026', ts: 1, snippet: 'See you', labels: ['DRAFT'] };
        if (tool === 'inbox' && body.query === 'in:drafts') return new Response(JSON.stringify({ result: { messages: window.__sentDraft || window.__deletedDraft ? [] : [draftMail], next_page: null } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (tool === 'thread' && body.id === 'td1') return new Response(JSON.stringify({ result: { id: 'td1', messages: [{ ...draftMail, body: 'See you at 5', body_html: window.__richDraft || '', attachments: [{ id: 'a1', filename: 'map.pdf', size: 9 }], ...window.__savedDraft }] } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (tool === 'save_draft') {
          window.__saveArgs = body;
          if (!body.id) return new Response(JSON.stringify({ result: { saved: true, id: 'dm9', thread_id: 'td9', to: body.to, cc: body.cc } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
          window.__savedDraft = { id: 'dm2', to: body.to, subject: body.subject, ...(body.body != null ? { body: body.body } : {}) };
          return new Response(JSON.stringify({ result: { saved: true, id: 'dm2', thread_id: 'td1', to: body.to, cc: body.cc } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'delete_draft') {
          window.__deletedDraft = body.id;
          return new Response(JSON.stringify({ result: { deleted: true } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'send_draft') {
          window.__sentDraft = body.draft;
          return new Response(JSON.stringify({ result: { sent: true } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'inbox') {
          const accts = body.accounts?.length ? body.accounts : [body.account || 'me@example.com'];
          const merged = accts.flatMap((a) => mailByAcct[a] || []).sort((a, b) => (b.ts || 0) - (a.ts || 0));
          return new Response(JSON.stringify({ result: { messages: merged, next_page: null } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'thread') {
          window.__lastMailThreadAcct = body.account || '';
          return new Response(JSON.stringify({ result: { id: body.id, messages: [{ id: 'm_' + body.id, from: 'Lead <lead@work.com>', to: body.account, subject: 'Combined Inbox Spec', date: 'Tue, 1 Dec 2026', body: 'Hello combined inbox', body_html: '<p>Hello combined inbox</p>', attachments: [] }] } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'mark_read') return new Response(JSON.stringify({ result: { read: body.id } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (u.startsWith('/api/apps/github/call/')) {
        const tool = u.split('/').pop();
        const body = JSON.parse(opts?.body || '{}').args || {};
        const ghSaved = (window.__ghSaved ||= []);
        const ghMine = [{ name: 'owner/atomic', private: false, description: 'Personal AI workspace', stars: 120, forks: 8, language: 'Python', default_branch: 'main', url: 'https://github.com/owner/atomic' }];
        const ghStarred = [{ name: 'vercel/next.js', private: false, description: 'The React Framework', stars: 128000, forks: 27000, language: 'TypeScript', default_branch: 'canary', url: 'https://github.com/vercel/next.js' }];
        if (tool === 'my_repos') return new Response(JSON.stringify({ result: ghMine }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (tool === 'starred_repos') return new Response(JSON.stringify({ result: ghStarred }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (tool === 'saved_repos') return new Response(JSON.stringify({ result: ghSaved.slice() }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (tool === 'save_repo') {
          const norm = String(body.repo || '').replace('https://github.com/', '').replace(/\\/+$/, '');
          const hit = [...ghMine, ...ghStarred].find((x) => x.name === norm) || { name: norm, private: false, description: body.description || 'Saved repo', stars: body.stars || 0, language: body.language || '', url: 'https://github.com/' + norm };
          if (!ghSaved.some((x) => x.name === hit.name)) ghSaved.push(hit);
          return new Response(JSON.stringify({ result: hit }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'unsave_repo') {
          const idx = ghSaved.findIndex((x) => x.name === body.repo);
          if (idx >= 0) ghSaved.splice(idx, 1);
          return new Response(JSON.stringify({ result: { removed: body.repo } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'read_repo') {
          const hit = [...ghMine, ...ghStarred, ...ghSaved].find((x) => x.name === body.repo) || { name: body.repo, private: false, description: '', stars: 0, forks: 0, language: '', default_branch: 'main', url: 'https://github.com/' + body.repo };
          return new Response(JSON.stringify({ result: hit }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'read_readme') {
          return new Response(JSON.stringify({ result: { repo: body.repo, path: 'README.md', content: '# ' + body.repo + '\\n\\nWelcome to **' + body.repo + '**!' } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'list_issues') {
          return new Response(JSON.stringify({ result: { repo: body.repo, issues: [{ number: 12, title: 'Improve README support', state: 'open', author: 'sahil', labels: ['enhancement'] }] } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'read_issue') {
          return new Response(JSON.stringify({ result: { number: body.number, title: 'Improve README support', state: 'open', author: 'sahil', body: 'issue words', thread: [] } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'list_prs') {
          return new Response(JSON.stringify({ result: { repo: body.repo, pulls: [{ number: 15, title: 'Add glass UI', state: 'open', author: 'sahil', branch: 'feat/glass', draft: false }] } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
      }
      return origFetch(url, opts);
    };
  })(); true`);
}

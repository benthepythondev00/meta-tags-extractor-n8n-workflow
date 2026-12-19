import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const workflowPath = path.join(root, 'workflows', 'meta-tags-watch.json');
const workflow = JSON.parse(fs.readFileSync(workflowPath, 'utf8'));
const node = workflow.nodes.find((item) => item.type === 'n8n-nodes-base.code');
assert.ok(node, 'workflow must contain the Code node');
assert.equal(node.name, 'Compare metadata snapshot');
const code = node.parameters.jsCode;

const rawRows = JSON.parse(fs.readFileSync(path.join(root, 'examples', 'raw-run.json'), 'utf8'));
assert.equal(rawRows.length, 3);

const settings = {
  urls: 'https://apify.com, https://example.com, https://www.python.org',
  maxUrls: 25,
  includeUnchanged: 'false',
  slackWebhookUrl: 'https://hooks.slack.com/services/REPLACE/WITH/YOUR/WEBHOOK',
};

function runCode(input, staticData, config = settings) {
  const $input = { all: () => input.map((json) => ({ json })) };
  const $getWorkflowStaticData = (scope) => {
    assert.equal(scope, 'global');
    return staticData;
  };
  const $ = (name) => {
    assert.equal(name, 'Set watch settings');
    return { first: () => ({ json: config }) };
  };
  const fn = new Function('$input', '$getWorkflowStaticData', '$', code);
  return fn($input, $getWorkflowStaticData, $);
}

function clone(value) {
  return structuredClone(value);
}

// HTTP node expression maps comma and newline separated input to the Actor urls array.
const httpNode = workflow.nodes.find((item) => item.name === 'Run Meta Tags Extractor');
const bodyExpression = httpNode.parameters.body;
assert.ok(bodyExpression.startsWith('={{') && bodyExpression.trim().endsWith('}}'));
const expression = bodyExpression.trim().slice(3, -2).trim();
const evalBody = new Function('$json', `return (${expression});`);
const body = JSON.parse(evalBody({
  urls: 'apify.com, https://example.com\nhttps://apify.com/ # duplicate\nHTTPS://WWW.PYTHON.ORG',
  maxUrls: 2,
}));
assert.deepEqual(body, { urls: ['https://apify.com', 'https://example.com'] });
const defaultBody = JSON.parse(evalBody({ urls: '', maxUrls: 25 }));
assert.deepEqual(defaultBody.urls, ['https://apify.com', 'https://example.com', 'https://www.python.org']);
const cappedBody = JSON.parse(evalBody({ urls: 'https://a.example,https://b.example,https://c.example', maxUrls: 1 }));
assert.deepEqual(cappedBody.urls, ['https://a.example']);

// First run: every returned page is new, normalized, checked and stored.
const staticData = {};
let out = runCode([rawRows], staticData);
assert.equal(out.length, 1);
const first = out[0].json;
assert.equal(first.count, 3);
assert.equal(first.change_count, 3);
assert.equal(first.new_count, 3);
assert.equal(first.changed_count, 0);
assert.equal(first.failed_count, 0);
assert.equal(first.recovered_count, 0);
assert.equal(first.pages_audited, 3);
assert.equal(first.pages_with_issues, 2);
assert.equal(first.total_issue_count, 10);
assert.equal(first.subject, 'SEO metadata watch: 3 changes across 3 pages');
assert.equal(first.slackWebhookUrl, settings.slackWebhookUrl);
assert.equal(first.changes.length, 3);
assert.equal(Object.keys(staticData.metaTagsWatchSeen).length, 3);
assert.deepEqual(first.changes.map((row) => row.url), [
  'https://apify.com',
  'https://example.com',
  'https://www.python.org',
]);
const apify = first.changes[0];
assert.equal(apify.change_type, 'new');
assert.equal(apify.title, 'Apify: Marketplace of ready-to-run tools for AI');
assert.equal(apify.title_length, 47);
assert.equal(apify.description_length, 143);
assert.equal(apify.canonical_url, 'https://apify.com');
assert.equal(apify.canonical_matches_url, true);
assert.equal(apify.robots, 'index,follow');
assert.equal(apify.twitter_card, 'summary_large_image');
assert.equal(apify.og_image, 'https://apify.com/og-image?title=Thousands+of+tools%0Afor+your+AI');
assert.deepEqual(apify.issues, []);
assert.equal(apify.issue_count, 0);
const example = first.changes[1];
assert.deepEqual(example.issues, [
  'title_too_short',
  'missing_description',
  'missing_canonical',
  'missing_og_title',
  'missing_og_image',
  'missing_twitter_card',
]);
assert.equal(example.description, '');
assert.equal(example.description_length, 0);
const python = first.changes[2];
assert.deepEqual(python.issues, [
  'title_too_short',
  'description_too_short',
  'missing_canonical',
  'missing_twitter_card',
]);
assert.ok(first.digest.startsWith('SEO metadata watch: 3 changes across 3 pages\n\n1. https://apify.com'));
assert.ok(first.digest.includes('change: new page'));
assert.ok(first.digest.includes('issues: title_too_short, missing_description'));
assert.ok(first.digest.includes('Powered by https://apify.com/benthepythondev/meta-tags-extractor'));
assert.ok(/Processed \d{4}-\d{2}-\d{2}T/.test(first.digest));

// Second run with identical rows returns no items so Slack and Sheets are skipped.
out = runCode([rawRows], staticData);
assert.deepEqual(out, []);
assert.equal(Object.keys(staticData.metaTagsWatchSeen).length, 3);

// includeUnchanged emits every page with the unchanged label and zero changes.
out = runCode([rawRows], staticData, { ...settings, includeUnchanged: 'true' });
assert.equal(out.length, 1);
assert.equal(out[0].json.count, 3);
assert.equal(out[0].json.change_count, 0);
assert.equal(out[0].json.unchanged_count, 3);
assert.equal(out[0].json.subject, 'SEO metadata audit: 3 pages, 0 changes');
assert.ok(out[0].json.digest.includes('change: unchanged'));

// Title change wins priority and keeps the old value in previous_values.
let state = {};
runCode([rawRows], state);
let changedRows = clone(rawRows);
changedRows[0].title = 'A new Apify title for testing';
out = runCode([changedRows[0]], state);
assert.equal(out.length, 1);
assert.equal(out[0].json.changes[0].change_type, 'title_changed');
assert.equal(out[0].json.changes[0].changed_fields, 'title');
assert.equal(JSON.parse(out[0].json.changes[0].previous_values).title, rawRows[0].title);
assert.ok(out[0].json.digest.includes('title: Apify: Marketplace of ready-to-run tools for AI -> A new Apify title for testing'));
assert.equal(out[0].json.changed_count, 1);

// Description, canonical, robots, social, alternates and other updates.
state = {};
runCode([rawRows], state);
changedRows = clone(rawRows);
changedRows[0].description = 'A different description';
out = runCode([changedRows[0]], state);
assert.equal(out[0].json.changes[0].change_type, 'description_changed');

state = {};
runCode([rawRows], state);
changedRows = clone(rawRows);
changedRows[0].canonical_url = 'https://apify.com/other';
out = runCode([changedRows[0]], state);
assert.equal(out[0].json.changes[0].change_type, 'canonical_changed');
assert.ok(out[0].json.changes[0].issues.includes('canonical_mismatch'));
assert.ok(out[0].json.digest.includes('canonical_url: https://apify.com -> https://apify.com/other'));

state = {};
runCode([rawRows], state);
changedRows = clone(rawRows);
changedRows[0].robots = 'noindex,nofollow';
out = runCode([changedRows[0]], state);
assert.equal(out[0].json.changes[0].change_type, 'robots_changed');
assert.ok(out[0].json.changes[0].issues.includes('noindex'));

state = {};
runCode([rawRows], state);
changedRows = clone(rawRows);
changedRows[0].open_graph.image = 'https://apify.com/new-og.png';
out = runCode([changedRows[0]], state);
assert.equal(out[0].json.changes[0].change_type, 'social_changed');
assert.equal(out[0].json.changes[0].changed_fields, 'og_image');

state = {};
runCode([rawRows], state);
changedRows = clone(rawRows);
changedRows[0].twitter_card.card = 'summary';
out = runCode([changedRows[0]], state);
assert.equal(out[0].json.changes[0].change_type, 'social_changed');
assert.equal(out[0].json.changes[0].changed_fields, 'twitter_card');

state = {};
runCode([rawRows], state);
changedRows = clone(rawRows);
changedRows[0].alternates = [{ href: 'https://example.com/de', hreflang: 'de' }];
out = runCode([changedRows[0]], state);
assert.equal(out[0].json.changes[0].change_type, 'alternates_changed');
assert.equal(out[0].json.changes[0].hreflang_count, 1);
assert.equal(out[0].json.changes[0].alternates_text, 'de: https://example.com/de');

state = {};
runCode([rawRows], state);
changedRows = clone(rawRows);
changedRows[0].meta_tag_count = 28;
out = runCode([changedRows[0]], state);
assert.equal(out[0].json.changes[0].change_type, 'updated');
assert.equal(out[0].json.changes[0].changed_fields, 'meta_tag_count');

// Multiple changes keep the highest priority label and list every changed field.
state = {};
runCode([rawRows], state);
changedRows = clone(rawRows);
changedRows[0].title = 'Changed title first';
changedRows[0].description = 'Changed description second';
out = runCode([changedRows[0]], state);
assert.equal(out[0].json.changes[0].change_type, 'title_changed');
assert.equal(out[0].json.changes[0].changed_fields, 'title, description');
assert.deepEqual(Object.keys(JSON.parse(out[0].json.changes[0].previous_values)), ['title', 'description']);

// Fetch failure keeps the last good metadata, reports once, and recovers later.
state = {};
runCode([rawRows], state);
const failed = clone(rawRows[0]);
Object.assign(failed, {
  final_url: null,
  status_code: null,
  title: null,
  description: null,
  robots: null,
  canonical_url: null,
  open_graph: {},
  twitter_card: {},
  alternates: [],
  meta_tag_count: 0,
  error: 'ConnectError: timeout',
});
out = runCode([failed], state);
assert.equal(out.length, 1);
assert.equal(out[0].json.changes[0].change_type, 'fetch_failed');
assert.deepEqual(out[0].json.changes[0].issues, ['fetch_failed']);
assert.equal(out[0].json.changes[0].changed_fields, 'error');
assert.equal(out[0].json.changes[0].title, '');
assert.ok(out[0].json.digest.includes('error: (none) -> ConnectError: timeout'));
assert.equal(state.metaTagsWatchSeen['https://apify.com'].failed, true);
assert.equal(state.metaTagsWatchSeen['https://apify.com'].title, rawRows[0].title);

out = runCode([failed], state);
assert.deepEqual(out, []);

const failed2 = clone(failed);
failed2.error = 'TimeoutError: read timed out';
out = runCode([failed2], state);
assert.equal(out[0].json.changes[0].change_type, 'fetch_failed');
assert.equal(JSON.parse(out[0].json.changes[0].previous_values).error, 'ConnectError: timeout');

out = runCode([rawRows], state);
assert.equal(out.length, 1);
assert.equal(out[0].json.changes[0].change_type, 'recovered');
assert.equal(out[0].json.changes[0].changed_fields, '');
assert.equal(out[0].json.changes[0].issues.length, 0);
assert.equal(out[0].json.recovered_count, 1);
assert.equal(state.metaTagsWatchSeen['https://apify.com'].failed, false);

// A brand new failed URL is reported, repeated failure is quiet, no_results is ignored.
const newFailedState = {};
const newFailed = {
  input: 'https://broken.example',
  url: 'https://broken.example',
  final_url: null,
  domain: 'broken.example',
  status_code: null,
  title: null,
  description: null,
  robots: null,
  canonical_url: null,
  open_graph: {},
  twitter_card: {},
  alternates: [],
  meta_tags: [],
  meta_tag_count: 0,
  error: 'ConnectError: refused',
};
out = runCode([newFailed], newFailedState);
assert.equal(out[0].json.changes[0].change_type, 'fetch_failed');
assert.equal(out[0].json.changes[0].changed_fields, '');
assert.equal(out[0].json.failed_count, 1);
out = runCode([{ status: 'no_results' }], newFailedState);
assert.deepEqual(out, []);
out = runCode([], newFailedState);
assert.deepEqual(out, []);
assert.equal(Object.keys(newFailedState.metaTagsWatchSeen).length, 1);

// Duplicate URL prefers the successful row.
const duplicateState = {};
const duplicateFailed = clone(rawRows[1]);
duplicateFailed.status_code = null;
duplicateFailed.final_url = null;
duplicateFailed.error = 'timeout';
out = runCode([duplicateFailed, rawRows[1]], duplicateState);
assert.equal(out[0].json.changes.length, 1);
assert.equal(out[0].json.changes[0].fetch_ok, true);

console.log('workflow code harness: all checks passed');

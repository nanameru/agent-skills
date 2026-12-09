#!/usr/bin/env node
/**
 * CURE Instagram browser posting automation (Playwright / CDP).
 *
 * Defaults to a safe preview stop right before clicking "Share" / "シェア".
 * Pass --publish explicitly to actually publish the post.
 */

import fs from "node:fs";
import path from "node:path";
import os from "node:os";

const INSTAGRAM_URL = "https://www.instagram.com/";
const MAX_CAROUSEL_IMAGES = 10;
const SUPPORTED_IMAGE_EXTS = new Set([".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"]);

function usage(code = 0) {
  console.log(`Usage:
  node instagram_browser_post.mjs [options]

Connection (choose one unless --dry-run):
  --cdp-url <url>           Connect to an existing logged-in Chrome via CDP (e.g. http://127.0.0.1:9222)
  --user-data-dir <dir>     Launch persistent Chromium profile (use with --login-only on first run)

Post content:
  --images <path...>        1 to 10 local image file paths
  --caption <text>          Caption text inline
  --caption-file <path>     Read caption text from UTF-8 file

Safety & diagnostics:
  --expected-account <handle>  Verify logged-in Instagram handle (e.g. @cure_new_account); required with --publish
  --publish                 Actually click Share / シェア (default: stop before Share and save preview screenshot)
  --login-only              Open Instagram for manual login and exit when Enter is pressed
  --screenshot-dir <dir>    Directory to save step screenshots
  --dry-run                 Validate arguments, image files, and caption without launching a browser
  --help                    Show this help
`);
  process.exit(code);
}

function expandPath(raw) {
  if (!raw) return "";
  const expanded = raw.startsWith("~/") ? path.join(os.homedir(), raw.slice(2)) : raw;
  return path.resolve(expanded);
}

function parseArgs(argv) {
  const args = {
    cdpUrl: null,
    userDataDir: null,
    images: [],
    caption: "",
    captionFile: null,
    expectedAccount: null,
    publish: false,
    loginOnly: false,
    screenshotDir: null,
    dryRun: false,
  };

  for (let i = 0; i < argv.length; i++) {
    const token = argv[i];
    if (token === "--help" || token === "-h") usage(0);
    else if (token === "--publish") args.publish = true;
    else if (token === "--login-only") args.loginOnly = true;
    else if (token === "--dry-run") args.dryRun = true;
    else if (token === "--cdp-url") args.cdpUrl = argv[++i];
    else if (token === "--user-data-dir") args.userDataDir = argv[++i];
    else if (token === "--caption") args.caption = argv[++i] ?? "";
    else if (token === "--caption-file") args.captionFile = argv[++i];
    else if (token === "--expected-account") args.expectedAccount = argv[++i];
    else if (token === "--screenshot-dir") args.screenshotDir = argv[++i];
    else if (token === "--images") {
      while (i + 1 < argv.length && !argv[i + 1].startsWith("--")) {
        args.images.push(argv[++i]);
      }
    } else {
      throw new Error(`Unknown argument: ${token}`);
    }
  }
  return args;
}

function validateArgs(args) {
  if (!args.loginOnly) {
    if (args.images.length === 0) {
      throw new Error("At least one image is required via --images");
    }
    if (args.images.length > MAX_CAROUSEL_IMAGES) {
      throw new Error(`Instagram supports at most ${MAX_CAROUSEL_IMAGES} images per post`);
    }
  }

  const resolvedImages = args.images.map((img) => {
    const abs = expandPath(img);
    if (!fs.existsSync(abs)) {
      throw new Error(`Image file not found: ${abs}`);
    }
    const ext = path.extname(abs).toLowerCase();
    if (!SUPPORTED_IMAGE_EXTS.has(ext)) {
      throw new Error(`Unsupported image extension '${ext}': ${abs}`);
    }
    return abs;
  });

  let caption = args.caption;
  if (args.captionFile) {
    const capPath = expandPath(args.captionFile);
    if (!fs.existsSync(capPath)) {
      throw new Error(`Caption file not found: ${capPath}`);
    }
    caption = fs.readFileSync(capPath, "utf8").trim();
  }

  const expectedAccount = args.expectedAccount
    ? args.expectedAccount.trim().replace(/^@/, "").toLowerCase()
    : null;
  if (expectedAccount && !/^[a-z0-9._]+$/.test(expectedAccount)) {
    throw new Error(`Invalid Instagram handle for --expected-account: '${args.expectedAccount}'`);
  }
  if (args.publish && !expectedAccount) {
    throw new Error("--expected-account <handle> is required when using --publish to prevent posting to the wrong account");
  }

  if (!args.dryRun && !args.cdpUrl && !args.userDataDir) {
    throw new Error("Specify either --cdp-url or --user-data-dir (or use --dry-run)");
  }

  return {
    ...args,
    expectedAccount,
    images: resolvedImages,
    caption,
    userDataDir: args.userDataDir ? expandPath(args.userDataDir) : null,
    screenshotDir: args.screenshotDir ? expandPath(args.screenshotDir) : null,
  };
}

async function saveShot(page, screenshotDir, name) {
  if (!screenshotDir) return null;
  fs.mkdirSync(screenshotDir, { recursive: true });
  const filePath = path.join(screenshotDir, `${Date.now()}-${name}.png`);
  await page.screenshot({ path: filePath, fullPage: false });
  return filePath;
}

async function clickFirstVisible(page, locators, label, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    for (const makeLocator of locators) {
      const loc = makeLocator(page).first();
      if (await loc.isVisible().catch(() => false)) {
        await loc.click();
        return;
      }
    }
    await page.waitForTimeout(300);
  }
  throw new Error(`Could not find visible element for '${label}' within ${timeoutMs}ms`);
}

async function isLoginRequired(page) {
  if (page.url().includes("/accounts/login")) return true;
  const loginInput = page.locator('input[name="username"]');
  return await loginInput.first().isVisible().catch(() => false);
}

async function loadPlaywright() {
  try {
    return await import("playwright");
  } catch {
    throw new Error(
      "Playwright is not installed. Run `npm install playwright` (or `npm install -g playwright`) before browser posting."
    );
  }
}

async function runBrowser(config) {
  const { chromium } = await loadPlaywright();
  let browser = null;
  let context = null;
  let shouldCloseContext = false;

  if (config.cdpUrl) {
    browser = await chromium.connectOverCDP(config.cdpUrl);
    context = browser.contexts()[0] || (await browser.newContext());
  } else {
    fs.mkdirSync(config.userDataDir, { recursive: true });
    context = await chromium.launchPersistentContext(config.userDataDir, {
      headless: false,
      viewport: { width: 1280, height: 900 },
    });
    shouldCloseContext = true;
  }

  const page = context.pages()[0] || (await context.newPage());
  const screenshots = [];

  try {
    await page.goto(INSTAGRAM_URL, { waitUntil: "domcontentloaded", timeout: 45000 });
    await page.waitForTimeout(2500);

    if (config.loginOnly) {
      console.log(
        JSON.stringify({
          ok: true,
          mode: "login-only",
          message: "Complete Instagram login in the browser window, then press Ctrl+C or close the browser.",
        })
      );
      await new Promise((resolve) => {
        page.on("close", resolve);
        process.on("SIGINT", resolve);
      });
      return;
    }

    if (await isLoginRequired(page)) {
      const shot = await saveShot(page, config.screenshotDir, "login-required");
      if (shot) screenshots.push(shot);
      throw new Error(
        "Instagram login is required. Sign in manually first (using --login-only or your CDP Chrome session) and re-run."
      );
    }

    if (config.expectedAccount) {
      const expectedHref = `/${config.expectedAccount}/`;
      const profileLink = page.locator(`nav a[href="${expectedHref}"], a[role="link"][href="${expectedHref}"]`).first();
      const matched = await profileLink.isVisible({ timeout: 5000 }).catch(() => false);
      if (!matched) {
        const shot = await saveShot(page, config.screenshotDir, "account-mismatch");
        if (shot) screenshots.push(shot);
        throw new Error(
          `Logged-in Instagram account does not match --expected-account '${config.expectedAccount}'. Aborting before upload.`
        );
      }
    }

    // 1. Open Create modal ("作成" / "Create" / "New post")
    await clickFirstVisible(
      page,
      [
        (p) => p.locator('a[role="link"]:has-text("作成")'),
        (p) => p.locator('a[role="link"]:has-text("Create")'),
        (p) => p.locator('svg[aria-label="新規投稿"]').locator(".."),
        (p) => p.locator('svg[aria-label="New post"]').locator(".."),
        (p) => p.getByRole("link", { name: /^(作成|Create|New post)$/i }),
      ],
      "Create post button"
    );

    // Optional submenu ("投稿" / "Post")
    const postSubmenu = [
      (p) => p.getByRole("link", { name: /^(投稿|Post)$/i }),
      (p) => p.getByRole("button", { name: /^(投稿|Post)$/i }),
      (p) => p.locator('span:text-is("投稿")'),
      (p) => p.locator('span:text-is("Post")'),
    ];
    await page.waitForTimeout(600);
    for (const makeLocator of postSubmenu) {
      const loc = makeLocator(page).first();
      if (await loc.isVisible().catch(() => false)) {
        await loc.click();
        break;
      }
    }

    // 2. Upload images via file input
    const fileInput = page.locator('input[type="file"]').first();
    await fileInput.waitFor({ state: "attached", timeout: 15000 });
    await fileInput.setInputFiles(config.images);
    await page.waitForTimeout(1500);
    const uploadShot = await saveShot(page, config.screenshotDir, "01-uploaded");
    if (uploadShot) screenshots.push(uploadShot);

    // 3. Crop step -> Next ("次へ" / "Next")
    await clickFirstVisible(
      page,
      [
        (p) => p.getByRole("button", { name: /^(次へ|Next)$/i }),
        (p) => p.locator('div[role="button"]:has-text("次へ")'),
        (p) => p.locator('div[role="button"]:has-text("Next")'),
      ],
      "Crop Next button"
    );
    await page.waitForTimeout(1000);

    // 4. Filter step -> Next ("次へ" / "Next")
    await clickFirstVisible(
      page,
      [
        (p) => p.getByRole("button", { name: /^(次へ|Next)$/i }),
        (p) => p.locator('div[role="button"]:has-text("次へ")'),
        (p) => p.locator('div[role="button"]:has-text("Next")'),
      ],
      "Filter Next button"
    );
    await page.waitForTimeout(1000);

    // 5. Fill caption
    if (config.caption) {
      const captionBox = page
        .locator('div[aria-label="キャプションを入力…"], div[aria-label="Write a caption..."], textarea[aria-label*="キャプション"], textarea[aria-label*="caption" i]')
        .first();
      await captionBox.waitFor({ state: "visible", timeout: 15000 });
      await captionBox.click();
      await captionBox.fill(config.caption);
      await page.waitForTimeout(500);
    }

    const previewShot = await saveShot(page, config.screenshotDir, "02-before-share");
    if (previewShot) screenshots.push(previewShot);

    if (!config.publish) {
      console.log(
        JSON.stringify(
          {
            ok: true,
            published: false,
            stopped_before_share: true,
            images_count: config.images.length,
            screenshots,
            message: "Stopped before Share (safe default). Inspect screenshot and re-run with --publish to post.",
          },
          null,
          2
        )
      );
      return;
    }

    // 6. Click Share ("シェア" / "Share")
    await clickFirstVisible(
      page,
      [
        (p) => p.getByRole("button", { name: /^(シェア|Share)$/i }),
        (p) => p.locator('div[role="button"]:has-text("シェア")'),
        (p) => p.locator('div[role="button"]:has-text("Share")'),
      ],
      "Share button"
    );

    // Wait for completion dialog ("投稿がシェアされました" / "Your post has been shared")
    const sharedConfirmation = page
      .locator('text=/投稿がシェアされました|Your post has been shared|Post shared/i')
      .first();
    try {
      await sharedConfirmation.waitFor({ state: "visible", timeout: 45000 });
    } catch {
      const failShot = await saveShot(page, config.screenshotDir, "03-share-failed");
      if (failShot) screenshots.push(failShot);
      throw new Error(
        "Instagram share confirmation did not appear within 45s. Post may have failed; do not mark items as posted."
      );
    }
    await page.waitForTimeout(1500);

    const doneShot = await saveShot(page, config.screenshotDir, "03-shared");
    if (doneShot) screenshots.push(doneShot);

    console.log(
      JSON.stringify(
        {
          ok: true,
          published: true,
          images_count: config.images.length,
          screenshots,
        },
        null,
        2
      )
    );
  } finally {
    if (shouldCloseContext && context) {
      await context.close().catch(() => null);
    }
    if (browser) {
      await browser.close().catch(() => null);
    }
  }
}

async function main() {
  try {
    const parsed = parseArgs(process.argv.slice(2));
    const config = validateArgs(parsed);

    if (config.dryRun) {
      console.log(
        JSON.stringify(
          {
            ok: true,
            dry_run: true,
            published: false,
            would_publish: config.publish,
            expected_account: config.expectedAccount,
            images: config.images,
            caption_length: config.caption.length,
            connection: config.cdpUrl ? { type: "cdp", url: config.cdpUrl } : { type: "persistent", dir: config.userDataDir },
          },
          null,
          2
        )
      );
      return;
    }

    await runBrowser(config);
  } catch (err) {
    console.error(`instagram_browser_post error: ${err.message}`);
    process.exit(1);
  }
}

main();

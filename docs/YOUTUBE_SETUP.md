# Setting up YouTube

You do this once. It takes about 30 minutes, costs nothing, and ends with ARVEX able to say "YouTube is connected." After that ARVEX can read your channel numbers and comments, post the comment replies you say yes to, and upload a Short you approved, always as private with a publish time. It never makes a video public at once. Google changes its screens now and then, so a button may be named a little differently; the order stays the same.

You need: your own Google account (not a shared or work one), your phone for one text message, and the ARVEX folder open.

## 1. Make your channel

1. Open <https://www.youtube.com> and click **Sign in**. Use the Google account you want the channel on.
2. Click your round profile picture at the top right, then **Create a channel**.
3. Type a channel name, then click **Create channel**.

## 2. Verify the channel with your phone

An unverified channel can't upload videos longer than 60 seconds (so no full Shorts) and can't use custom thumbnails. Verifying takes one minute.

1. Open <https://www.youtube.com/verify>.
2. Choose your country, choose **Text me**, and type your mobile number.
3. Click **Get code**, type the six digits from the text, and click **Submit**.

## 3. Make a free Google Cloud project

This is where the sign-in "key" for ARVEX lives. No card is needed.

1. Open <https://console.cloud.google.com> and sign in with the same Google account. Accept the terms if asked.
2. Click the project picker at the top (next to "Google Cloud"), then **New project**.
3. Name it `ARVEX`, leave the rest, and click **Create**. Wait a few seconds, then make sure `ARVEX` is the project shown at the top.

## 4. Turn on the two YouTube APIs

1. In the search bar at the top, type `YouTube Data API v3`, click it, then click **Enable**.
2. Search for `YouTube Analytics API`, click it, then click **Enable**.

## 5. Set up the consent screen (important: In production)

1. Open the menu (three lines, top left), then **APIs & Services**, then **OAuth consent screen** (newer screens call it **Google Auth platform**; click **Get started**).
2. App name: `ARVEX`. User support email: your email. Click **Next**.
3. Audience: choose **External**. Click **Next**.
4. Contact email: your email. Click **Next**, tick the agreement, then **Continue** and **Create**.
5. Open **Audience**. Under **Publishing status**, click **Publish app**, then **Confirm**. It must say **In production**.

Why: while the app says **Testing**, Google deletes the sign-in after 7 days and you would have to sign in every week. **In production** it lasts. It is only your own app, used only by you, so it does not need Google's review.

## 6. Make the Desktop sign-in client

1. Open **Clients** (older screens: **APIs & Services**, then **Credentials**, then **Create credentials**, then **OAuth client ID**).
2. Click **Create client**. Application type: **Desktop app**. Name: `ARVEX desktop`. Click **Create**.
3. A box shows a **Client ID** and a **Client secret**. Copy both. You can open them again later from the client's page.

## 7. Put them in `.env`

1. In Command Prompt in the ARVEX folder, type `notepad .env` and press **Enter**.
2. Fill in these two lines with what you copied, with nothing after the `=` except the value:

   ```
   GOOGLE_CLIENT_ID=...
   GOOGLE_CLIENT_SECRET=...
   ```

3. Press **Ctrl+S** to save, close Notepad, and restart ARVEX.

Never share these two lines or commit `.env`; it is git-ignored.

## 8. Sign in once

1. Say **"ARVEX, connect YouTube"** (you can also type it) while you are at the PC.
2. Your browser opens Google's sign-in. Choose the same account.
3. Google shows **"Google hasn't verified this app"**. That's expected: you made the app yourself. Click **Advanced**, then **Go to ARVEX (unsafe)**. You only do this once.
4. Tick the boxes for the four permissions (view your YouTube account, view your YouTube Analytics reports, see, edit and delete your YouTube videos, ratings, comments and captions, and manage your YouTube videos) and click **Continue** (or **Allow**). The third one is Google's name for the comment-reply permission: ARVEX uses it only to post the replies you say yes to. The fourth is for uploads: ARVEX uses it only for a Short you approved, always as private.
5. The page says you can close the tab. ARVEX says **"YouTube is connected."** You have 2 minutes from step 1; if it runs out, say "connect YouTube" again.

If your browser can't be opened, ARVEX prints the link in its console window: copy it into a browser.

## Check, and undo

- **"ARVEX, is YouTube connected?"** answers yes or no, and says what to do if it's no. It never opens the browser by itself.
- **"ARVEX, disconnect YouTube"** removes the sign-in from this PC and asks Google to forget it. If you're offline it says so; then remove ARVEX at <https://myaccount.google.com/connections> to finish.

## What ARVEX can see

- **Reading:** your channel's numbers and comments (the two read-only permissions).
- **Changing:** only posting a comment reply, after you hear the drafts and say yes ("send those replies"), and uploading a Short you approved in "review the Short", after you say yes to "upload the Short", always as private with a publish time (YouTube makes it public then). ARVEX never deletes, edits, likes or hides anything on YouTube, even though Google's wording for the permissions says it could.

The sign-in is kept in Windows Credential Manager under `ARVEX/oauth/youtube` (open it from the Start menu, **Windows Credentials**), not in `.env` or in a file, and goes nowhere except Google.

**Signed in before 28 Oct 2026?** That sign-in doesn't have the two newer permissions (comment replies and uploads). The weekly numbers keep working, but "check YouTube comments" and "upload the Short" ask you to sign in again. Say **"ARVEX, connect YouTube"** once more and tick all four boxes.

## If something goes wrong

| ARVEX says | What to do |
| --- | --- |
| "A step of the YouTube setup guide is missing" | Step 7: the id or secret isn't in `.env`, or ARVEX wasn't restarted |
| "Google didn't accept the client id and secret" | Copy them again from step 6; make sure the client type is **Desktop app** |
| "Sign-in didn't finish" | You didn't click Allow in 2 minutes, or you unticked a permission. Say "connect YouTube" again |
| "YouTube needs you to sign in again" | Google ended the sign-in (for example you removed ARVEX from your account, or the consent screen is still on **Testing**: step 5) |
| "I can't reach Google right now" | Check the internet and ask again |
| "I can't work out Melbourne time on this PC" | The Shorts posting slots need Windows' missing time zone data. In the ARVEX folder run `.venv\Scripts\pip install tzdata` (or double-click `scripts\setup.bat` again), then restart ARVEX. Nothing was uploaded |
| "I can't reach the comments yet. Say 'connect YouTube'..." | The sign-in is missing the reply permission (an older sign-in, or the third box was unticked). Say "connect YouTube" and tick all four |

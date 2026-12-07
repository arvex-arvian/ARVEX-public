### Gumroad listing and cover images

ARVEX drafts, you publish. It never opens, logs in to or posts to Gumroad. The only outside call is the Claude draft, which gets just the product's facts (idea, sheet or section names). If Claude can't be reached, a plain template fills the listing in, so the command still works offline. Files go to `data\shop\<id>\listing\`: `listing.md` (title, description, tags, price suggestion, then the publish steps for a first-time seller), `listing.json`, `cover.png` (1280x720), `thumbnail.png` (600x600) and `preview.png` (1280x720, what's inside). Title is at most 80 characters, the description 300 to 2,000, and there are 3 to 10 lower-case tags of at most 20 characters; the "What's inside" list comes from the real product, never from Claude. Open the product and read the listing before you paste it.

| Say | What happens |
| --- | --- |
| "write the listing", "write the listing for the budget planner" | Works on a product that passed its checks (the most recently made one if you name none). Says "Writing the listing for the budget planner." at once, then "Listing's ready: Budget planner, eight tags. Covers are on the side screen." Saying it again makes a fresh draft |
| "show me the cover", "show the covers" | Shows the three images on the first side screen. With side screens off it names the folder instead |
| "hide the cover", "close that" (while shown) | Closes the view. The **G** key on the face toggles it too |
| "read me the listing" | Reads the title and the first sentence of the description |


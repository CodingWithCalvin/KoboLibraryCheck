# Kobo Library Check

Compare a connected Kobo with a saved calibre virtual library. The report counts each device copy and each distinct calibre record, then lists the titles that explain the difference.

## Using the report

1. Load `KoboLibraryCheck.zip` under **Preferences → Plugins → Load plugin from file** and restart calibre.
2. Connect the Kobo over USB, tap **Connect**, and wait for calibre to finish reading the device.
3. Open **Kobo Library Check** on the toolbar and choose a virtual library. The plugin uses that library’s saved search, independent of the book list or search currently on screen.
4. Select a discrepancy to see the associated files, their locations, and any available ISBNs. Use the results filter to see confirmed matches or the search box to find a title.

## Managing duplicate copies

Choose **Manage duplicate copies…** to see every copy of a confirmed duplicate, including the one counted under **In both**. Compare its source, file type, Kobo format, reading status, ISBN and path. A sideloaded file ending in `.kepub.epub` has the EPUB file extension and can be identified by the reader as Kobo EPUB.

Check the individual copies you want to remove, then choose **Review removal…**. The review lists the copies you will remove and keep. Leave at least one downloaded copy of each title on the Kobo. Confirming removal uses calibre’s Kobo driver and can also remove device-side bookmarks, highlights and reading progress associated with those copies.

### Copy reading history before removing a duplicate

1. In the report, select the title and choose **Copy reading history…**.
2. Choose the copy you read as the **source**, and the edition you want to keep as the **destination**. Use the file path and reading status to tell copies apart.
3. Review both entries and the values that will replace the destination’s reading history. Confirm to copy the reading status, percentage, last-read date and first-open flag. The original timestamp is preserved.
4. After the transfer, calibre updates the destination’s **Collections** column in the Device view. A finished book shows **Read** immediately, including in an active collection search. Both copies stay on the reader. To remove one later, use **Manage duplicate copies…**.

Chapter locations, bookmarks and highlights belong to a particular edition. They stay with their original copy. The percentage indicates progress and does not move the destination to the corresponding page.

The Kobo count comes from calibre’s device list across main memory and storage cards. It includes sideloaded books. Filters in the reader’s **My Books**, and the Kobo driver’s settings for showing previews, recommendations and archived books, can affect which entries appear in each view.

| Result | Meaning |
| --- | --- |
| In both | A device entry accounts for one calibre record in the selected virtual library. |
| Extra device copy | Another entry on the Kobo matches the same calibre record. Different editions can appear here. |
| Outside virtual library | The device entry matches a calibre record outside the selected virtual library. |
| Device only | The plugin found no matching calibre record. |
| Library only | The selected calibre record has no confirmed device match. |
| Needs review | Several records could match, or the identifiers conflict. The explanation lists candidates. |

The plugin checks calibre’s current device links and UUIDs, edition identifiers, and unique title-and-author matches. It leaves ambiguous matches for review. Comparing is read-only. The plugin saves the virtual-library selection in calibre’s GUI preferences.

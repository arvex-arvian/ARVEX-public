# Split tickets

Status at `main` commit `714a777` (21 Nov 2026). Back to the [summary](README.md).

Every row is merged unless it says otherwise. "PR" is the pull request that did the split.
Ticket and PR numbers link inside the repo's own tracker.

## Round 1 (#1627-#1635)

| Ticket | What it split | Status | PR |
| --- | --- | --- | --- |
| #1627 | HQ `hq.js`: shared rules into `hq-core.js` | merged (rest in #1712) | #1638 |
| #1628 | Voice command list: one file per command | merged | #1726 |
| #1629 | `.env.example` and `CONFIGURATION.md` into `config.d/` fragments | merged | #1636 |
| #1630 | `arvex/assistant.py` into small modules | open: parent of stages 1-7 below, all merged | stages |
| #1631 | `arvex/main.py` into `arvex/startup/` | merged | #1639 |
| #1632 | `arvex/brain.py` into `arvex/brain/` | merged | #1637 |
| #1633 | `scripts/office_manager.py` and `office_dashboard.py` | merged (dashboard part in #1711) | #1640 |
| #1634 | `watch/office_read.py`, `self_checks.py`, `autopilot/jobs.py` | merged | #1643 |
| #1635 | Office runbook: one file per section | merged | #1800 |

## Round 2 (#1708-#1715)

| Ticket | What it split | Status | PR |
| --- | --- | --- | --- |
| #1708 | `arvex/brain/` files | merged | #1829 |
| #1709 | `watch/merge_queue.py`, `self_checks.py`, `office_checks.py` | merged | #1827 |
| #1710 | `arvex/config.py` into the `arvex/config/` package | merged | #1814 |
| #1711 | `scripts/office_dashboard.py` | merged | #1828 |
| #1712 | HQ `hq.js`, `hq-watch.js`, `hq-range.js` | merged | #1831 |
| #1713 | `arvex/phone.py` into `phone_*.py` | merged | #1833 |
| #1714 | `scripts/gitea/gh` into `scripts/gitea/ghlib/` | merged | #1838 |
| #1715 | `web/face.js` (and `phone.js`, finished in #1860) | merged | #1844 |

## Round 3: `arvex/` top level and packages

| Ticket | What it split | Status | PR |
| --- | --- | --- | --- |
| #1728 | `arvex/` part 1 | merged | #1848 |
| #1729 | `arvex/` part 2: apps, voiceid, workbrain, screens, stt, server | merged | #1791 |
| #1730 | `arvex/` part 3: echo, glitches, tvboard, starter, google_oauth, tts | merged | #1797 |
| #1731 | `arvex/` part 4: memory, update, jobs, monitors, tvduck, hub | merged | #1795 |
| #1732 | `arvex/` part 5 | merged | #1806 |
| #1733 | `arvex/` part 6 | merged | #1798 |
| #1734 | `arvex/` part 7 | merged | #1788 |
| #1735 | `arvex/autopilot/` | merged | #1796 |
| #1736 | `arvex/browser/` | merged | #1793 |
| #1737 | `arvex/calls/` | merged | #1787 |
| #1738 | `arvex/freelance/` | merged | #1790 |
| #1739 | `arvex/meetingport/` | merged | #1789 |
| #1740 | `arvex/notes/` | merged | #1794 |
| #1741 | `arvex/notify/` | merged | #1799 |
| #1742 | `arvex/providers/` | merged | #1801 |
| #1743 | `arvex/publish/` | merged | #1792 |
| #1744 | `arvex/shop/` | merged | #1810 |
| #1757 | `arvex/startup/` (#1759, #1761, #1762 were duplicates, closed) | merged | #1822 |
| #1764 | `arvex/tools/` | merged | #1832 |
| #1765 | `arvex/watch/` | merged | #1834 |

## Round 3: `arvex/skills/` and `arvex/youtube/`

| Ticket | What it split | Status | PR |
| --- | --- | --- | --- |
| #1745 | skills part 1 | merged | #1804 |
| #1746 | skills part 2 | merged | #1807 |
| #1747 | skills part 3 | merged | #1809 |
| #1748 | skills part 4 | merged | #1821 |
| #1749 | skills part 5 | merged | #1808 |
| #1750 | skills part 6 | merged | #1803 |
| #1751 | skills part 7 | merged | #1824 |
| #1752 | skills part 8 | merged | #1805 |
| #1753 | skills part 9 (#1755 was a duplicate, closed) | merged | #1817 |
| #1766 | youtube part 1 | merged | #1836 |
| #1767 | youtube part 2 | merged | #1812 |
| #1768 | youtube part 3 | merged | #1813 |
| #1769 | youtube part 4 | merged | #1811 |

## Round 3: `assistant.py` in stages (parent #1630)

| Ticket | What it split | Status | PR |
| --- | --- | --- | --- |
| #1754 | Stage 1: small classes and helpers into `assistant_parts/` (#1756, #1758, #1760 were duplicates) | merged | #1802 |
| #1784 | Stage 2: notes methods | merged | #1839 |
| #1785 | Stage 3: capture, mic and wake | merged | #1840 |
| #1786 | Stage 4: routing, controls, approvals, speech out | merged | #1849 |
| #1853 | Stage 5: start-up, triggers, main loop | merged | #1858 |
| #1854 | Stage 6: playback, voice lock, exchanges | merged | #1863 |
| #1855 | Stage 7: the rest; `assistant.py` now 118 lines | merged | #1864 |
| #1870 | `assistant_parts/reply.py` (was 259) via `own_commands.py` | merged | #1871 |

## Round 3: `web/`, `dashboard/` and `scripts/`

| Ticket | What it split | Status | PR |
| --- | --- | --- | --- |
| #1780 | `web/` part 1 | merged | #1825 |
| #1782 | `web/` part 2: `list-card.js` | merged | #1815 |
| #1783 | `web/phone/`: preview, quick, phone.css | merged | #1819 |
| #1860 | `web/phone/phone.js` into `phone-*.js` | merged | #1862 |
| #1865 | `web/phone/index.html` back under 200 | merged | #1866 |
| #1770 | `dashboard/index.html` | merged | #1847 |
| #1771 | `dashboard/hq/` | merged | #1826 |
| #1772 | `scripts/` part 1 | merged | #1837 |
| #1773 | `scripts/` part 2 | merged | #1846 |
| #1774 | `scripts/` part 3 | merged | #1830 |
| #1775 | `scripts/` part 4: `changelog_fragments.py` | merged | #1816 |
| #1776 | `scripts/gitea/` backup and restore | merged | #1820 |
| #1777 | `scripts/office/plan.py` | merged | #1818 |
| #1778 | `scripts/office-pc/` part 1 | merged | #1843 |
| #1779 | `scripts/office-pc/` part 2 | merged | #1823 |
| #1851 | `scripts/hq_jobs.py` | merged | #1852 |
| #1856 | `scripts/office-pc/disk_watch.py` | merged | #1857 |

**Tally:** 9 round-1, 8 round-2 and 58 round-3 tickets. All merged except #1630, which is
still open only as the parent of the seven merged `assistant.py` stages.

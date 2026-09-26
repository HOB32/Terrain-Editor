# BR1315 login protocol findings

Client version: 1.0.326.439939. Image base: 0x140000000.
These addresses were inspected in a locally running executable image; they are
not portable offsets for other client versions. No executable bytes were patched.

- LoginRequest writer RVA 0x26f1bc0: byte opcode followed by six strings, each
  encoded as LE32 byte length and UTF-8 bytes. Names in the text serializer at
  RVA 0x26f7880: Session, Fingerprint, Locale, ThirdPartyAuthTicket,
  ThirdPartyUserId, ThirdPartyId. The old LoginUdp_11 schema instead uses
  integers for the last four fields.
- LoginReply reader RVA 0x26f26b0: opcode byte, LoggedIn bool, Status u32,
  ResultCode u32, IsMember bool, IsUnderage bool, IsInternal bool, Namespace
  string, AccountFeatures array, ApplicationPayload blob, ErrorDetails array,
  IpCountryCode string, IpLocationInfo structure, EmailAddress string,
  EmailStatus u32. Names confirmed against serializer RVA 0x26f8050.
- IpLocationInfo reader RVA 0x26f1fa0: ip string, ipv6 bool, countryCode,
  countryName, region, latitude, longitude, zipCode, ispName, domainName strings.
- CharacterSelectInfoReply reader RVA 0x26f71d0: opcode 0x0c, status u32,
  bypass-lock bool, character count u32, followed by records. An empty list is
  exactly ten bytes. Character records use three u64 values before status and
  payload; the old server's 32-bit server ID is incompatible.

- ServerListReply reader RVA 0x26f7420: opcode 0x0e, count u32, records.
  Base record reader RVA 0x18c8f80 and text serializer RVA 0x26f7be0:
  Id u64, Name string, NameId u32, Description string, DescriptionId u32,
  ApplicationData string, AccessExpression string, DbProcessor bool, State u8.
  Outer record then has CreatedFromDb bool, PopulationOobData string,
  AllowedAccess bool (text serializer RVA 0x26f6d70). State semantics and
  ApplicationData content have not yet been established.

The real client accepted LoginReply (authentication=1, resultCode=0, status=1)
and subsequently requested opcodes 13 and 11. The empty server-list reply moved
the client to CONNECTING, with “Failed to find a login host” in its log.
The handler now replies with one local development host and an empty character
list. Empty ApplicationPayload was accepted at login. Real-client validation
of the populated server-list reply remains pending.
Character creation and ClientProtocol_1315 gameplay are not implemented. Unit
tests do not establish playability. Local code reload occurs on each incoming
packet, retaining authenticated clients; it does not replay previously handled
requests automatically.

Server metadata findings: RVA 0x13838e0 converts the wire server record to the
client's runtime record. PopulationOobData is XML rooted at Population, read by
RVA 0x137b750. XML initialization sets attribute mode (RVA 0xdaeb00).
IsLogin maps to runtime offset 0xf6, DC to 0x100; host selection at RVA 0x137e2d0
requires IsLogin, AllowedAccess (0xf5), matching DC, and suitable State bits
(bit 2 rejects down servers; bit 1 is conditional on the lock-bypass flag).
Population fields: PctCap, QPctCap, PingAdr, Rulesets, MName, Mode, IsLogin,
IsWL, IsEvt, PL, PopLock, GP, BP, DC, Platform, StartupTime, MaxPop, Fac collection.
ApplicationData uses ServerInfo XML with Region and Subregion attributes.
These findings support a local host-selection experiment, not gameplay support.

The real client subsequently reached character naming, confirming host selection.
Name-check request writer RVA 0x1bf0620 writes the base opcode, an additional
type byte, and two strings. Reply reader RVA 0x1bef970 reads the same base/type
header (RVA 0x18c9120), two strings, and status u32. Handler RVA 0x137f6f0 checks
status==1 for success. Tunnel envelope reader RVA 0x26f2920 uses opcode, u64
server ID, and length-prefixed payload. Reply opcode 2 follows the older local
server protocol; echoing the request type is provisional pending real-client
validation. Neither unit tests nor persona configuration establish character
creation or playability.

Correction from real-client capture: the 28-byte admin request begins
`10 0100000000000000 0f000000 95 01`: tunnel opcode 16, route 1, payload
length 15, packet family 0x95, subtype 1. Earlier treating the first payload
byte as the old protocol's name-check opcode was wrong. The handler now uses
0x95/0x02 for the reply, preserving route 1. Real-client reply acceptance remains
pending. Route 0 support was not the cause of the captured rejection.

Startup recovery: backed up UserOptions.ini, changed HideUi=1 to HideUi=0, and
removed forced STEAMID/H1Z1_OVERRIDE_STEAMID environment values. The next real
client reached CharacterCreateOrDelete. Because these changes were combined,
the specific cause of the blank title screen is not isolated.

Real-client validation: the corrected 0x95/2 name response was accepted; the UI
marked the name available and clicking Create produced opcode 5, 101 bytes.
CharacterCreateReply reader RVA 0x26ed6d0 consumes opcode 6, status u32,
character ID u64. Request constructor RVA 0x26fab70 packages a u64 server ID
and application blob; serializer RVA 0x26f1700 still needs field verification.
Creation's application payload, durable character data, character-list payload
and world login are outstanding. Do not send a success reply merely to dismiss
the spinner before those are implemented.

Character implementation: request writer RVA 0x26f1700 confirms opcode/u64 route/
blob. Blob writer RVA 0x1beee10: empire u8; head, profile, gender u32; name string;
skin tone and hair u32; platform structure (RVA 0x1bef080) u32 plus four strings.
Platform fields are consumed but not persisted. Appearance names are confirmed
by caller RVA 0x137d930. The local store persists the name, appearance, server ID
and stable character ID before sending creation success; same-name retries reuse
the record for this single local account.

Character-list consumer RVA 0x1382b50 calls payload reader RVA 0x1379720: name
string, empire byte, eight u32 fields (rank, progress, head, model, gender,
profile, skin tone, hair), two u32-count arrays, trailing u64. Empty arrays are
supported by readers RVA 0xe3c860 and 0x137ab60. The implementation supplies empty
loadouts/item definitions, zero rank/progress/model/date; appearance rendering
and real-client acceptance remain unverified. Character login/world support is
still outstanding. Eight local tests pass, including authenticated persistence
and listing; they do not establish live-client playability.

Live validation after implementation: client received CharacterCreateReply
(13 bytes), requested lists again, received CharacterSelectInfoReply (100 bytes),
then sent CharacterLoginRequest opcode 7 (125 bytes) and entered
cClientRunStateLoggingIn. Thus creation and populated-list acceptance are
confirmed. The saved record exists before the reply. CharacterLoginRequest is
currently unimplemented; no world endpoint or gameplay success is advertised.

Subsequent implementation: opcode 7 writer RVA 0x26f1900 has character u64,
server u64, application blob. Reply reader RVA 0x26f22a0 reads opcode 8,
character u64, server u64, status u32, application blob. Application reader
RVA 0x18c8cc0 and constructor RVA 0x18ca2d0 establish header 95/0d, u32,
two strings, encryption-key blob, encryption type u32 (default 3), two u64,
three strings and feature bits u64. The local reply supplies address, ephemeral
ticket, key, character/session IDs and local names in those fields. Live
acceptance and the exact semantic meaning of the first u32 remain unverified.
The gateway uses the checkout's SOE transport and h1emu-core gateway codec;
it validates character, ticket expiry and ClientProtocol_1315 before success.
No BR1315 initialization/world data is sent yet. Eleven tests pass, including
invalid/expired/replayed gateway ticket rejection, without logging tickets.

Live validation: the real client accepted the 182-byte CharacterLoginReply,
entered NetInitialize, connected to loopback UDP 1117 with ExternalGatewayApi_3,
and authenticated with ClientProtocol_1315 and the saved character ID. Gateway
received 609-byte and 605-byte tunneled packets beginning 41 0b 00 00. Client
remains in Connecting. Packet-name registration function RVA 0x189b650
identifies base opcode 0x41 as ClientLog (not 1080's Lobby family); 0x63 is
InitializationParameters, 0x14 SendZoneDetails, 0x65 ClientInitializationDetails.
Existing 1080 world serializers cannot be used unchanged. This establishes
the handoff but not main-menu or playable-world support.

## World bootstrap investigation

Implemented world1315.cjs with InitializationParameters (wire 0x63) and
SendZoneDetails (0x14). Twelve tests pass. The real client explicitly logged
`RECEIVED=ZoneDetails - LoginZone` after receiving the 211-byte zone packet.
It remains in Connecting, and FailedLoadAssets reports LoginZone.map absent.
The presence of LoginZone_x64_0.pack2 and LoginZone_x64_1.pack2 and a local
CommonData/ZoneData/LoginZone folder does not prove the selected scene metadata
is correct. Zone type 4 and numeric IDs are provisional development values.

Initialization consumer: RVA 0xefce20, decoder 0xe48d38: opcode, two u32-length
strings, ruleset map (count u32; zero accepted). The implementation uses
LIVE_KOTK / SKU_Is_KotK and no rulesets. Zone reader RVA 0xe23d50 reads name,
zone type u32, bool, sky structure, five u32 values, u64, bool, two strings,
two bools, u32, compressed settings. Sky reader RVA 0xe2e910 consumes 21 floats,
string and 12 floats. Settings reader RVA 0xe2f8d0 consumes compressed length
and decompressed length, then LZ4; decompressed collection reader RVA 0xe345a0.
The empty collection is four zero bytes encoded as a five-byte literal block.

World dispatcher RVA 0xeede90 uses a byte-index table at RVA 0xef2ab8 indexed
by opcode minus 3, then a u32 target table at RVA 0xef281c. Initialization
dispatches at RVA 0xef05e0; zone details at RVA 0xeee4a2; SendSelfToClient at
RVA 0xeee7e5. This avoids guessing handlers from old 1080 packet names.

SendSelfToClient envelope reader RVA 0xe23c20: opcode 3, u32-length player blob,
two strings. Player blob reader RVA 0xe16d80 is not implemented yet. Its prefix
is three u64 values, u32 model, two strings, two u32 tint values, three strings,
then additional appearance fields. Unlike the 1080 schema, there is no packed
transient ID between the second and third u64. The remainder invokes numerous
identity/profile/inventory/account decoders and needs further mapping before
sending a valid local player. Do not send an empty player blob as success.

packet-registry1315.json records 1,094 registrations with source addresses,
family and subtype labels. IDs are internal packed IDs, not automatically wire
opcodes. Relevant families: inventory 0x13, in-game purchases 0x24, coin store
0x62, items 0x9b, crate opening 0xe1. Items subtypes include crate lookup (2),
crate reward contents (31), open account crate (57), preview rewards (58), and
open via crate session (59). These handlers and local catalog/inventory state
remain unimplemented. No marketplace, crate or main-menu success is claimed.

## Packed assets and minimal player record

Read-only pack inspection indexed 74,003 assets. Hash matches recovered
LoginZone.zone, Models.txt, HeadTypes.txt, SkinTones.txt, ClientItemDefinitions.txt,
marketing schema and billboard tables. Proprietary extracted data remains in
work/recovered-assets, outside the deliverable folder. Format reference:
https://github.com/rayschpp/soe-pack2/blob/master/soe-pack2.js
The inspection script uses 64-bit bounds checks, CRC64 filename matching and
bounded decompression. LoginZone.zone exists; LoginZone.map was not found.

An isolated Unicorn experiment executes the player reader and nested decoder
routines from the existing image, with unrelated runtime/object callbacks
stubbed. It found an empty-collection record length of 841 bytes. The populated
admin record (two name fields plus the recovered head filename) consumes exactly
877 bytes, leaves parser flags 0000 and returns normally in that experiment.
This checks the tested decoder path, not full game semantics or menu readiness.
Nonempty inventories/profiles and runtime callback effects are not validated.

world1315.cjs now sends SendSelfToClient and ZoneDoneSendingInitialData after
initialization and scene details, for the character bound to the one-use ticket.
Player ID/name/gender/head/skin-tone come from saved local character data.
Models.txt maps survivor male/female skins to IDs 9469/9474; HeadTypes.txt maps
head 3 to SurvivorFemale_Head_01.adr. Other player collections remain empty.
The real client advances to PostInitialize after this player record, then exits
with code 4294967295. The main menu is not working.

## Profile and shutdown investigation

The native profile reader at 0x140e18980 consumes 88 bytes with an empty ability
collection. Player profile count is at baseline offset 222, followed by profile
records and the selected profile ID. The revised record includes saved profile
270 and selects it. Its isolated decode consumes exactly 965 bytes with flags
0000; fourteen service tests pass. A real-client retry still exits in
PostInitialize. The missing-profile hypothesis therefore has not resolved the
failure; the supplied profile's runtime semantics remain unverified.

ClientLog diagnostics now read the bounded file/message prefix without rejecting
trailing metadata, and redact session values. Temporary one-shot shutdown
debugging scripts are kept in work only; they restore their process-memory
breakpoints before detaching and do not patch the executable on disk. Tool-run
clients exited earlier with a critical-error stack, which is not evidence of
the user's PostInitialize failure. A capture from a normal desktop launch is
needed to distinguish those paths. The normal desktop run on 2026-09-17 at
02:18 UTC terminated immediately after debugger attachment: TerminateProcess
was called for the current process with code 0xDEADC0DE. This differs from the
earlier PostInitialize exit of 0xFFFFFFFF and appears triggered by attachment.
The one-shot marker was consumed, and all debugger-launch code has now been
removed from run-local.cjs. Do not use the work debugger helpers for further
client testing. ServerLogLevel is enabled to capture ordinary client diagnostics.
Status monitoring ignores stale Run records from previous client instances.

Static follow-up located the concrete PostInitialize method at 0x140f40ab0,
via vtable 0x143788dd8 slot 0x110. Its explicit false return is caused by a
failed world-loader call at 0x1429aa430. That routine selects the loader using
the received zone type and passes the zone name to it. This identifies a
different possible failure from the earlier first-profile hypothesis, but a
normal runtime diagnostic is still needed to confirm it. No zone-type guess
has been changed on this evidence alone.

## Normal-run scene diagnostics (02:24 UTC)

The debugger-free desktop run again reaches PostInitialize and exits 0xFFFFFFFF.
The repaired ClientLog reader captures missing LoginZone.map, LoginZone.odd and
LoginZone.cob warnings. These do not establish that those files are mandatory:
loader 0x1427f4cc0 requests .odd and .cob, then unconditionally calls
0x14254b740. That creates the packed terrain class (0x142565570), whose base
class reads the available LoginZone.zone through 0x14336ce10. The missing legacy
files can therefore precede an attempted packed-zone load.

World type 4 is explicitly registered at 0x140f41735. It is the only registration
found through 0x1429aa6d0. Do not change the type based solely on legacy-file
warnings. The packed terrain path is 0x14254b740 -> 0x14256f390 -> 0x14336bef0
-> vtable slot 0x30 -> 0x14336ce10. Several scene callback bodies are not usable
in the earlier saved executable image, so static tracing stops short of proving
the actual failure within that path.

A one-use state/snapshot-scene-code-once marker enables work/snapshot-scene-code.py
on the next ordinary launch. It uses OpenProcess(0x0410), ReadProcessMemory and
GetExitCodeProcess only, for three fixed ranges of executable code; it never
attaches a debugger, changes memory, suspends a thread or inserts breakpoints.
Only changed code snapshots are saved under work/scene-code-<pid>, not game
account data or arbitrary process memory. The capture expires after 150 seconds
or client exit. Its purpose is analysis; no fix to the scene exit is claimed.

## Persistent local account and complete handoff test

local-account.cjs now creates a persistent UUID account named admin in
state/local-account.json. It adopts the existing characters16.json without
changing its bytes. Both launcher entry points use that account. Each launch
gets a fresh eight-hour in-memory session, shared by the HTTP broker and login
handler. Expired/revoked sessions cannot create or select a character. The
login handler checks that its character store belongs to the configured account.
World grants keep that account ID and a snapshot of the chosen character;
issuing a grant for a mismatched character ID is rejected.

Sixteen tests pass. The new complete-flow test uses the real HTTP endpoint,
login handlers, character persistence and GatewayProtocol codec with simulated
SOE transports. It follows authentication, idempotent character creation,
listing, character login, world login and SendSelf; it verifies the same
character ID/name and account ID across the handoff, rejects ticket reuse and
confirms revocation. A services-only startup on the normal ports also created
a valid local session. That smoke-test process was stopped afterward.
These tests establish session continuity, not a working scene or menu.

The scene-code snapshot came from PID 7116, which exited at the title screen;
the subsequent world-loading run did not capture new code. The latest snapshots
match the original image. Further static inspection showed that some apparently
unusable callback bodies were valid short jump/adjustment thunks followed by
padding. Following those thunks reaches the packed data parser at 0x143369740
through 0x14336bda0 -> 0x14336be10 -> 0x14256d5d0. That parser accepts ZONE
magic and reads a version plus section offsets; LoginZone.zone has version 7,
seven section offsets, and the expected header layout. The exact runtime exit
within/after scene initialization remains unconfirmed.

A filename audit found 255 direct model/texture/etc. references in the recovered
LoginZone.zone. All matched an installed pack index entry by full filename or
basename. This confirms those referenced names are present, not that every
asset's contents or transitive dependencies are valid. The audit is saved in
work/loginzone-asset-audit.json. Do not assume the scene needs downloading based
only on the earlier missing legacy .map/.odd/.cob warnings.

## 2026-09-17: concrete PostInitialize crash, empty settings replacement

Two normal-client minidumps (03:34:56 and 10:12:50 local time) record the same
access violation: 0xc0000005, read address 0 at RIP 0x140d4ba45. This is the
string-replacement routine, called from 0x1427e56fb (return 0x1427e5700), through
BaseAttachmentGroup::AddAttachment (return 0x14287331b), and PostInitialize
(return 0x140f40d63). The scene-loader call had already returned successfully.
These are application crash dumps, not the earlier debugger-triggered exit.

The replacement lookup uses key 0x8f15ddc2 in the shared StringHashToValue
manager at global 0x14476dc38. A read-only inspection of the next client at its
title screen found this key present with name Model.DescriptorReplaceString,
value <faction>. StringHashToValue.txt from data_x64_0.pack2 contains that same
record and 641 other defaults. The zone packet's compressed settings reader,
0x140e2f8d0 -> 0x140e345a0, first clears this manager, then reads its replacement
records. Our zero-count payload erased these values and caused the null lookup.

The corrected packet sends the complete installed defaults, not a guessed
single fallback. It reads only the StringHashToValue.txt entry (CRC64 name hash
c01788b0d19876a7) and bounded raw DEFLATE data from the installed pack; no
proprietary settings file is copied into this deliverable. Missing required
model defaults stop the launcher before starting the game.

Record wire format: u32 count; each record is u32 key, value string, u8 scope,
name string. String fields use u32 byte lengths. Scope defaults to 1 in the
native file parser (0x14279d614). The key hash uses the signed-shift Jenkins
variant: sar 6 and sar 11, not logical shifts (0x14279d2b4..0x14279d2ed).
The 642-record raw payload is 28,990 bytes, wrapped in a valid literal-only
LZ4 block. Isolated native execution confirms all 642 hashes, byte-exact native
LZ4 decompression, and full settings-reader consumption with flags 0000.
Container allocations/string storage/numeric caching are test stubs in that
reader experiment; this proves framing and data preservation, not menu success.
Nineteen Node tests passed at this stage. The subsequent real-client run
confirmed PostInitialize completes without that crash (see below).

## 2026-09-17: final loading-screen hang, ClientUpdate subtype width

Symptom: client sits on the last loading screen. Its own log repeats every 5 s:
`WaitForWorldReady Status: InitialZoneDataComplete=1 ReceivedPreloadDonePacket=0 ...
NetworkProximityUpdateComplete=0`. So ZoneDoneSendingInitialData (05) was accepted but the
two ClientUpdate confirmations never registered.

Cause: world-runtime1315.cjs sent them with a ONE-byte subtype (`11 18 01`, `11 31`).
The ClientUpdate handler (function 0x140ef7d70..0x140efb6b8) reads the family opcode byte and
then the subtype as a 16-bit LE word: `movzx edx, word ptr [rcx]` at 0x140ef7e4a. `11 18 01`
therefore decodes as subtype 0x0118, matches no case, and is dropped silently.

Fix: `11 18 00 01` (DoneSendingPreloadCharacters, one bool) and `11 31 00`
(NetworkProximityUpdatesComplete, no fields). Verified in the image:
case 0x18 at 0x140efa49c reads one bool and sets byte [client+0x38273] = 1;
case 0x31 at 0x140efa509 stamps the time at [client+0x38278]. Those are exactly the two
fields WaitForWorldReady (0x140f862a0) tests at +0x38273 and +0x38278.

This matches the 2016 protocol, whose opcode literals are three bytes (0x111900 = 11 19 00), and
the BR1315 registry ids (0x18001100, 0x31001100), which keep the spare high subtype byte.
This width applies to ClientUpdate and static views. Equipment and Character
families instead have byte subtypes; each family's reader must be checked.
Twenty tests passed at this stage. The real client accepted both confirmations:
ReceivedPreloadDonePacket became 1 and NetworkProximityUpdateComplete became
1789637440. A separate unlogged readiness gate still prevented the transition.

## 2026-09-17: profile reference data completes world readiness

Read-only inspection of the running client found byte [game+0x376de] = 0,
feature flag [game+0x38468] = 1, and loader pointer [game+0x38470] = null.
WaitForConfirmationPacket requires the first flag. It polls 0x1416f8100 on the
loader, but the loader is constructed only after a ProfileDefinitions reference
packet is accepted by 0x140f000b0. No such packet had been sent.

The reference envelope reader at 0x140e2ad40 reads opcode 15, an interned literal
name, decoded size, and a length-prefixed blob. The literal name uses a u16
length/flag word (0x2000 selects case-insensitive), name bytes and a NUL. Equal
decoded/stored lengths select the uncompressed path in 0x1427e7b50.

ProfileDefinitions contains u32 count, then u32 key and a profile record.
Native record reader 0x140e19340 consumes 103 bytes with empty collections.
The local preview record includes the selected profile ID, installed survivor
models 9469/9474, and camera dimensions. It is a development profile, not a
reconstruction of the complete retail ability/profile catalogue. The earlier
2016 profile schema lacks the final BR1315 u32 field; that field is included.
Isolated native execution verifies exact record/envelope consumption, profile
ID, model IDs and camera height, with reader flags 0000. The string-intern
table is stubbed in the envelope test; native literal parsing is exercised.

At 10:38:00 local time, the running client accepted the profile packet and
logged `WaitForWorldReady: waiting complete`, `World Ready`, then transitions
through PostWaitForFirstZone into cClientRunStateRunning. It sent `02 00` on
channel 0 (ClientFinishedLoading). At 10:38:03 it logged that its loading screen
was hidden. Live traffic continued afterward. This verifies the loading gate
was passed; it does not establish working gameplay, marketplace or crates.

The readiness handler now sends the profile before preload/proximity/done
confirmations after authenticated ClientIsReady. Selected profile IDs are carried
through the world grant. Completion matching uses the observed two-byte packet
on channel 0 so movement packets on other channels cannot mark loading complete.
Twenty-one tests pass. The observed successful transition used a handler loaded
into an existing local Node server; a complete fresh-start path remains to be
checked. No game memory was written and no debugger was attached to H1Z1.

## 2026-09-17: empty customisation screen, world mode in SendZoneDetails

Symptom: in the character customisation screen nothing renders (character, weapons, vehicles,
skin items). Client logs: 414x `ProxiedCharacterAttachmentGroup has no entries`, 207x `Invalid
Attachment Group load ... SurvivorFemale_Skin_01.adr`, `player does not have anything equipped in
the primary weapon slot`, 46x `SelectPreviewVehicleSkin: no vehicle selected for preview`.

Ruled out (all verified in the image): Equipment family 0x84 really reads a u8 subtype, then u32
profile and u64 character (0x1410eca50); body parser 0x1410e9300 = u32, string, string, slot list
(bare u32 count, 0x140e3c360), attachment list; attachment record 0x140e140a0 = four u32-length
strings, six u32 at +0x180..+0x194, list, bool; RequestAttachment logs equipSlotId from u32 #4 and
itemId from u32 #5, so the slot position in equipment1315.cjs is correct. The starter .adr names
all exist in the packs. The profile lookup 0x1410ec0e0 is find-or-create, not a silent exit.

Cause: SendZoneDetails. Zone reader 0x140e23d50 stores the FIRST of the five u32 values after the
sky block at struct +0x2c; the handler (0x140eee612) passes it to setter 0x140f74010, which writes
[game+0x389dc]. 49 functions branch on this field == 4. They are the front-end ones:
`AllowIdleDisconnect.LoginZone`, `frontEndNameplate%d`, spectate, crate icons and all of
ClientSkinItemManager (SetSkinItem, PreviewSkinItemCollectionWithCachedData, PreviewCrateSkinItem).
ClientSkinItemManager::HandleZoneDoneSendingInitialData (0x14114de40) runs
SelectEditorSkinItemCollectionId ONLY when the field is 4 (cmp at 0x14114df33). We sent 1, so the
client treated LoginZone as a gameplay world and never initialised the customisation editor.

Fix: world1315.cjs sends 4 (front-end lobby) as that value. In mode 4 the client skips
the attachment application in UpdateProxiedCharacterAttachments at 0x1410f1c2b;
appearance is driven by skin item collections. The equipment slot map still matters:
its nonempty count is required by the local actor's readiness check (see below).
Still missing and NOT fixed by this: the item data itself. The lists of weapons, vehicles and skins
come from inventory / account-item / skin-item packets (families 0x9b items, 0x13 inventory) that
the server does not send yet. Further live verification follows below.

## 2026-09-17: visible character, equipment readiness and relative camera angles

The static-view request is d6 01 00 + a length-prefixed view name. Replies use
d6 02 00, status, one location and one camera (88 bytes). Native readers
0x1418439e0, 0x141843400 and 0x1418431a0 consume the complete packet. The preview
anchor is (-10, 506.5, 271), away from the warehouse wall and helipad crates.

Equipment reply 84 01 has u32 profile ID, u64 character ID, a slot map and
attachments. The slot-map entry contains u32 key, u32 slot, u64 GUID and two
strings. Unique preview GUIDs preserve the derived one-to-one map. Native
0x1410ee310 requires a nonempty slot map; attachments alone left hide reason 2
set. Live inspection confirmed the four-slot reply clears actor+5590 and changes
the hide mask at actor+948 from 0x20 to 0. Reader 0x1410e9300 consumes all 555
bytes; the isolated check exercises native map/attachment readers with allocator
and container-storage stubs. This is not inventory ownership or cosmetic equip.

Character state 0f 0a + u64 ID + u64 state(1) + u32 time(1) is accepted by
0x141030e40. It enables the base actor's visibility state.

The remaining missing-character cause was the camera direction. The camera
transform routine 0x1412b1a40 computes a vector from camera position to the player
anchor, calculates atan2 yaw/pitch, then ADDS camera+180/+184 at 0x1412b1b7d and
0x1412b1b9a. These are look-at offsets, not absolute angles. The old PI-0.35 yaw
turned away from the actor. The reply now uses -0.35 and a pitch offset calculated
to aim at the relevant body height. FOV remains 55.

Live verification: a fresh Skin_01 launch at 11:56 reached Running; after the
camera correction, a game-window capture at about 12:00 shows the female base
character in Gear customization with the LoginZone scenery. No game memory was
written. The current runtime and subsequent launches use the corrected reply.
Twenty-five tests cover protocol boundaries, identity, nonempty unique equipment
slots and camera aim. Clothing and weapon preview bindings remain incomplete.

The user's suggested SurvivorFemale_CaucasianBase_FullBody.adr (model 9441)
exists, but a fresh launch fails to load its missing
SurvivorFemale_CaucasianBase_FullBody_Lod1.dma and exits with G18. That experiment
was reverted. Retained models are Skin_01 9474/9469. Asset-name presence alone is
not proof that all a model's dependencies exist.

## 2026-09-17: cosmetic catalogue, colour format and recovered wardrobe

Account inventory 9b11 supplies unique local instance IDs (0x7100000000000000
plus recipe ID), recipe ID and quantity 1. Skin manager 9b23 initializes both
current and named collections. Equip request 9b32 contains u32 1, u32 0,
collection, prototype and recipe; acknowledgement 9b24 contains collection,
prototype, u64 instance, recipe and flags byte. The native SetSkinItem handler
at 0x14114d470 updates both collections in lobby mode and refreshes the selected
slot cache. Sending full SetSkinItemManager afterwards clears that cache at
manager+130, causing another weighted choice between competing prototypes.
Equip now sends only the acknowledgement and persists the selection locally.

DynamicAppearanceDefinitions is sent using the 0x15 interned-name envelope,
decoded size and length-prefixed raw LZ4. BR1315 appearance map records contain
key, ID, item ID, model ID, gender, REQUIREMENT and shader group. The older
reference schema omitted REQUIREMENT; placing a shader group there prevented
colour application. The item-to-appearance map follows, then shader group to
parameter map. Parameter keys are unique local indices: the renderer hashes
the semantic string itself at 0x14105a634. Missing source texture groups are
excluded; authoring-machine paths to shipped default DDS files are normalized.

The completed wardrobe packet contains 3,478 appearance records, 1,641 item
associations, 1,454 groups and 80,434 parameters. All three isolated native
collection readers consumed exactly 4,516,473 bytes; native LZ4 matched the
prepared source. Live colour was confirmed before the wardrobe additions.

The local data pack merges 17 recovered wearable recipes and Lightning Magnum.
Models/AcctItemConversions/ClientItemDefinitions plus custom image/effect tables
are rebuilt together. English names use lookup2('Global.Text.' + NAME_ID),
with rebuilt locale entries and verified .dir byte offsets/MD5. Original game
files remain read-only. Each wardrobe model fit has verified skin weights and
all ADR mesh/material/texture dependencies. Female Reaver's actor incorrectly
used actorUsage=0, borrowSkeleton=0 despite its 130-bone weighted mesh; two new
local ADR copies retain original meshes and enable actorUsage=2/borrowSkeleton=1.

Lightning Magnum recipe 20001 converts to reward 20000, prototype 1718,
Weapons_Magnum_3P.adr and material effect 9001. Supplied class 25036 belongs to
another data version; this client's Magnum family uses 4096. Regional effect
definitions are retained. Their supplied colours are applied through native
pattern-tint group 40001 rather than stacking three additional emissive effects.
GQ gloves are intentionally pending. No substitute was authorized.

### G33 localization regression and correction

The initial merged update exited before normal log initialization. Offline
call tracing located the G33 call at 0x140f476ed after the string "Localization
initialization failed for locale %s!". The locale index reader 0x141d4c2d0 uses
0x141d4bff0 to parse hash, data offset, length and type. Record+8 is the DATA
OFFSET, and 0x141d4c356 rejects offsets that do not strictly increase, returning
0x3404. Appending new data while sorting only its hash index violates this rule.

Isolated native execution reproduced 0x3404 after 151 records of the rejected
index. The untouched 13,886-record index and corrected 13,904-record index both
return zero. The corrected writer rebuilds data and index together, copying
original records using their indexed byte lengths so embedded newlines survive.
The runtime was rolled back to the working files during diagnosis; that run
returned to cClientRunStateRunning. Subsequent fresh launches with the corrected
names and merged pack also reach the menu without G33. This does not by itself
verify that every wardrobe item renders correctly.

### Customize category omission and authored variants

UiDbSkinItemSlotPrototypeAccountItems is populated at 0x141a025a0. For each
SkinItemSlotItem prototype, 0x142848d90 enumerates the account conversion
manager's prototype index at manager+8e0. Loader 0x142849c90 joins conversions,
conversion group mappings and input groups/items; 0x14284a6d0 populates the
index from each conversion's input items. This index is independent of the
inventory grant and ClientSteamItems registry. Missing group mappings caused
all 18 new recipes to be omitted from Customize.

The builder now joins each new conversion to its prototype's existing group
and registers its reward as an input in the same group. Live read-only checks
confirm Magnum has 21 recipes including 20001, gloves include 20125, helmets
include 20101/20127/20133, shirts include 20111/20113/20117, and military
backpacks include 20107/20109.

All American gloves (reward 2284) have no dynamic appearance record. An icon
filename heuristic chose the generic Fingerless actor, dropping the existing
StitchedLeather_USFlag actor's baked colour palette. Verified authored variants
now take precedence over that generic fallback when identity matches and no
dynamic appearance record exists. This also repairs Flower Print Pants and
blue/pink bunny variants. Unrelated actor families are not substituted.

### Lightning Magnum effect corrections

Recipe 20001 now uses rarity 8 (yellow/gold, localized Ultra Rare), and its name
is Lightning Magnum. ItemSourceLookup entries describe all 18 local additions,
instead of displaying a missing-source error. The revised locale has 13,905
records and passes the isolated native reader.

The supplied Multiscroll effect's meshSize=0.327376 expands the handgun into a
large glowing mass. All 98 shipped Multiscroll examples have meshSize zero or
omit it. Zero removed the huge shell but the custom layer remained invisible
in the real third-person preview. The local import now uses a bounded 0.0015 m
surface offset, brightness 25/18 instead of 100/100, and
retains the supplied nonzero scrolling/flow. A subsequent auxiliary-mask change
to Weapons_Magnum_PM wrongly combined its red channel with the selected G/B
paint-mask channels: decoded coverage fell from 83.05% to 0.54%. The auxiliary
mask is restored to White_Mask, matching shipped surface-effect conventions.
The stock Magnum model's Weapons_Magnum_3P animation set and weapon parameters
remain in use; these corrections concern the animated material, not a new rig.

Scott confirmed the small-offset effect animates, but the base gun remained
white because reward 20000 used an empty shader group. It now points to group
40001, derived from shipped Magnum group 3246. PatternTintBaseColor0/1/2 use
the manifest's A/B/C colours (#121212, #1f55c8, #4870c7); Weapons_Magnum_PM
selects the regions. Donor decals, tiling and wear are disabled. The animated
effect and asset pack are byte-identical to the confirmed moving version;
only appearance data and its manifest change. The staged serialized values
and referenced textures are checked independently.

Live verification: the restarted isolated client shows recipe 20001 selected,
the blue Magnum surface, the yellow Ultra Rare label and the local source text.
Scott confirmed "Black and blue with moving lightning". Capture:
work/lightning-magnum-colour-verified.png.

## Combat-training queue exit (Claude, 2026-09-17)

Selecting server 2 in the lobby sends `d9 | u32 server | u32 1 | u64 character | u8 1 | u32 1`
(PlayerWorldTransferRequest); leaving the queue sends `db | u32 server`. The
server never answered, so the client sat in the queue UI forever.

- `da` PlayerWorldTransferReply: reader 0x140e23880 = `da | u8 result | u32 server`.
  Consumer 0x1413831b0 needs run state 0x1a, queue state [mgr+0x187] in {8,9} and
  [mgr+0x254]==server. result 1 -> queue state 9 (queued); result 0 -> queue state
  cleared WITHOUT logging in; 2/3 flag the server entry. So reply with 1, never 0.
- Queue exit is LoginBase `95 04 | u32 | u64 server | u8` (reader 0x1418c9fb0,
  handler 0x141380030, exact length 15). With the same state checks it looks the
  character up and calls login API 0x141bf7850 -> 0x1426fb9f0, i.e. the ordinary
  opcode-7 CharacterLoginRequest for that server (transport mode 0 = LoginUdp,
  mode 1 = named text request). `character-login16.handle` already maps server 2
  to worldMode `combat` -> PracticeZone.
- world-login1315.cjs now sends both on every `d9`. Expected log sequence:
  `world-queue-exit` -> `login16-request opcode 7` -> `world-gateway-login` ->
  `combat-initialized`. If opcode 7 never arrives the client is using transport
  mode 1 and that request path must be captured next.

### Queue exit, live result (2026-09-17 17:0x)

`da 01` + `95 04` was accepted (queue UI closed, no #QueueErrors.log line) but no
login followed: no opcode 7 and no new LoginUdp session. Reasons found:
- [mgr+0x181] is the `AutoLogin` ini flag (set at 0x140f4a9ff). With it,
  PostQueueNotify only runs TryAutoLogin 0x1413856c0, a no-op in queue state 8/9.
- Without it the login API 0x141bf7850 needs a live login-server session; the
  client logs out (LoginUdp opcode 3) once it is in the lobby.
- `95 04` event args (u32, u8) feed EVENT_SERVER_QUEUE_EXIT only.
Current approach: on `d9` for server 2 the lobby sends `da 01` and then the
LoginBase `95 0d` handoff itself (fresh combat ticket). Native 0x1418caac0 stores
a tunnelled 95/0d in the login API (+0x28) and calls runstate vt+0x90(1), the same
sink the LoginUdp opcode-8 reply uses. Log: `world-queue-exit handoff:true`, then a
second `world-gateway-login` and `combat-initialized` if the client reconnects.

### Lobby -> PracticeZone, second live result (2026-09-17 17:10)

The tunnelled `95 0d` handoff WORKS: the client opened a second gateway session with
the combat ticket (`world-gateway-login` #2) and consumed SendZoneDetails
(requested PracticeZone.map). It stayed in cClientRunStateRunning with the queue
UI, never asked for .odd/.cob and never sent ClientIsReady (04): a reconnect from
Running does not re-enter Connecting/WaitForFirstZone.
Next step: ClientBeginZoning (0x0b), reader 0x140e220f0 / consumer 0x140ef7880:
`0b | string zone | u32 type | f32x4 pos | f32x4 rot | sky(0x140e2e910) | u8 |
u32 worldMode | f32 | u32 x4 | u64 | u8 x3 | string | string | u32`.
world1315.initialize sends it for combat connections; order is read per connection
from state/combat-strategy.json (`beginZoning`: before (default) | after | only | none).
Log lines now carry `connection` so lobby and combat sessions can be told apart.

### PracticeZone reached (2026-09-17 17:19) and first gameplay fixes

ClientBeginZoning `before` SendZoneDetails on the combat connection works: NetInfo shows
"ClientGateway::Disconnect (Reason:World Transfer)" -> "Begin Zoning ZONE=PracticeZone" ->
WaitForZoneLoad -> WaitForConfirmationPacket -> Running / GAMESTATE_INGAME.

- Frozen player: SendSelf's empty collections leave all stats zero. `ClientUpdate.UpdateStat`
  = `11 0500 | u32 count | { u32 statId | u8 type | base | modifier }` (case 0x140ef8b00, list
  0x140e3fd60, element 0x140e15e40; type 0 = u32 pair, type 1 = f32 pair; needs the stat
  manager at [game+0x37680]+0x1710). stats1315.cjs sends the 57 reference stats (2 =
  MaxMovementSpeed, 3/4/5/7 = backpedal/crouch/sprint/strafe modifiers) from combat-runtime.
  `ClientUpdate.ModifyMovementSpeed` (11 1e00 | f32 | u8) only adds/removes a multiplier
  (0x141644670 / 0x14164e730); `ClientUpdate.Freeze` (11 2900 | u8) toggles state bit 0x2e.
- Customisation: ClientSkinItemsError.log "missing skin item collection, skinItemCollectionId=1"
  fired at ZoneDoneSendingInitialData because SetSkinItemManager was only sent on the first
  StaticView request. menu-scene now preloads catalogue/inventory/manager on ClientIsReady and
  world-runtime attaches last so the ready packets follow them.
- `world-position-sample` logs the first 40 channel-2 packets per connection in hex.

## Weapons and loadout (2026-09-17, research in work/loadout-research)

"player does not have anything equipped in the primary weapon slot" = 0x141664440 ->
GetEquippedItem 0x1411e3840(slot 7, from setting PrimaryWeaponSlotName=RHand). It needs an
equipment record for the current profile with slot 7 -> item GUID -> inventory item.
Item definitions are client-side (ClientItemDefinitions.txt); WEAPON definitions are server-only.

- ReferenceData `WeaponDefinitions`: referencePacket() envelope, reader 0x140e050c0, eight
  collections (weapons 0x140e38150, fire groups 0x140e35d30, fire modes 0x140e35f20 993-byte
  struct, player state groups 0x140e360c0, fire-mode->projectile 0x140e33f10, aim assist
  0x140e34fb0, two BR-only collections sent empty). A reader failure crashes the client on
  purpose (0x140f00664). weapon-definitions1315.bin comes from build_weapon_defs.py: recovered
  BR layouts + h1emu 2016 values (NOT KotK balance; new BR columns are zero/heuristic).
  Must precede ItemAdd. ProjectileDefinitions (0x140e04ec0 -> 0x140e26b70) is NOT decoded yet,
  so projectiles/tracers may not spawn.
- ClientUpdate.ItemAdd `11 0200 | u64 char | bool 1 | u32 len | blob`; blob = header 0x140e1fa20
  (u32 def, u32 tint, u64 guid, u32 count, sub-data byte 0, u32 LOADOUT SLOT (0 = inventory),
  u32 x3, bool 1, u64 owner, u32) + class part (generic: bool; weapon 0x14197b420: bool, u32 n +
  clip rounds, i8 groups {u32 fireGroup, i8 modes {u8,u32}}, fixed tail, two empty arrays) +
  trailer u32,u32,bool. Exact length required; char must equal the local player.
  BR1315 has NO containers: inventory is one flat list with two bulk counters
  (ClientUpdate.BulkUpdated `11 5200 | u64 | u32 used | u32 capacity`).
- Loadout.SetLoadoutSlots `76 04 | u64 char | u32 loadoutId | u32 n | n x {u32 key, u32 loadoutId,
  u32 slot, u32 itemDef, u64 guid, u32} | u32 currentSlot` (u8 subtype). Loadout 3: slot 1
  primary, 3 secondary, 4 tertiary, 7 fists - only three gun slots.
- Equipment `84 01`: weapon in hand = slot {7,7,guid} + attachment (3P model, 4th u32 = 7,
  5th u32 = item def).
- Ids: AR-15 item 10/weapon 6/group 6/.223 = 1429; AK-47 2229/1405/51/7.62 = 2325; shotgun
  1374/1374/16/12GA = 1511; Magnum 1718/1388/27/.44 = 1719.
weapons1315.cjs spawns AR-15 (slot 1, in hand), AK-47 (3), shotgun (4); Magnum + 240/240/60/60
reserve rounds as inventory items. state/combat-strategy.json {"weapons":false} disables it.

## Admin console (admin1315.cjs)

Client admin state is an XOR-protected global (0x141cab78a ^ key, read by 0x140ddb50a for
"IsAdminClient"); no direct writer found, so admin is server-side. Input: Command.ExecuteCommand
`09 4000 | u32 flhash(name) | string args` (assumed from 2016; every 06/09 packet is logged as
`admin-input`) or chat text starting with / or !. Replies: Chat.ChatText `06 0500 | string | u32 |
colour[4] | u32 | bool | bool` (reader 0x1416fc9d0, verified 32/32). Commands: help, admin,
speed, sprint, stat, freeze, give, ammo, loadout, say.

## Gameplay appearance and the unanswered-request bugs (2026-09-17)

Real tables used here live in the installed data pack (also unpacked at
"E:\marketing t420\...\PTS Modkit\april alll assets\data_x64_0"). Weapon DEFINITIONS are
server-only and are NOT in any client pack, so the fire-mode values still come from h1emu 2016.

- EquipmentSlotDefinitions.txt slot names: 1 Head, 2 Hands, 3 Chest, 4 Legs, 5 Feet, 7 RHand,
  10 Backpack, 27 Hair, 28 Face, 29 (face goggles), 100 (armour), 76 R_LongWeapon_1,
  78 R_ShortWeapon_1 (stowed weapon holsters - driven by the loadout, not the wardrobe).
- ItemUseOptions.txt: **142/144/146 = DragAndDropItem**, **143/145/147 = EquipItem**.
  The client log line `ClientItemUseManager::TryExpirePendingClientItemUseData, expired,
  itemId=2229, itemUseOption=144` therefore means: the player dragged the AK-47, the client sent
  Items.RequestUseItem `9b 2c` and the server never answered, so the pending use EXPIRED.
  Drag-and-drop AND weapon switching fail for this one reason - no reply to `9b 2c`.
- Gameplay skins: in lobby world mode 4 ClientSkinItemManager applies skin collection 1 to the
  preview character, so Equipment can carry plain models. In a gameplay zone that editor never
  initialises, so the worn models must be named directly in the Equipment attachments.
  outfit1315.cjs resolves each saved selection (prototype -> account skin item -> skin.output ->
  item definition) into {slot, model, alias}, last selection wins a contested slot, weapon slots
  are skipped, and slot 1 falls back to item 1679 Survivor<gender>_Head_Helmet_Motorcycle_Tintable.
- Weapon skins are NOT model swaps: skin 5455 for the AK-47 resolves to output 5454 whose
  MODEL_NAME is still Weapons_AK47_3P.adr with an empty TEXTURE_ALIAS, so the skin must ride on
  the item tint (ItemAdd header +0x0c, currently 0) or a shader parameter group. Undecided.
- `client-request` log events now capture, in full hex, every 9b / 72 / 76 / e4 / 0f20 / 0f64 /
  1144 packet the client sends, so these layouts can be decoded from real captures.

## Aim lock / "weapon is busy" root causes and the single wardrobe (2026-09-17 late)

Captured client traffic in the zone (client-request log events):
- `11 4400 | u32 | "ReloadWeapon" | "weapon is busy"` = NotifyServerOfStalledEvent: the weapon
  never left its busy state. `72` family: MultiWeapon wrapper `72 | u32 | 1f | u32 n | u32 len |
  inner`, inner `72 | u32 gameTime | u8 sub | u64 weaponGuid | ...`. Seen: FireStateUpdate (1),
  ReloadRequest (7), SwitchFireModeRequest (12), AimBlockedNotify (0x27). **Weapon.Fire (3) was
  never sent** - the client considered its aim blocked.
- `76 06 | u32 | u32 slot | u32 gameTime` = Loadout.SelectSlot (hotkeys/wheel). Answered now by
  re-sending Equipment 84 01 (hand slot 7 -> new GUID) + SetLoadoutSlots 76 04 (currentSlot).
- The client sent `1b` (14 bytes) every ~11 s: a GameTimeSync REQUEST. The server had never sent
  one. `1b | u64 unix seconds | f32 cycle speed | u8` (reader 0x141468a00, exact 14/14). Now sent
  after SendSelf and in reply to every request.

Fire-mode data: the FireMode constructor 0x1427fafb0 -> 0x1427fb070 seeds the struct before the
packet reader runs. work/firing-research/ctor_defaults.py extracts those 77 non-zero defaults
(firemode_ctor_defaults.json). Columns with no 2016 source now take them instead of zero:
TP_*_CAMERA_MOVE_SPEED / RETURN_SPEED = 1 (0 froze the ADS camera), RETICLE_MAX_DISTANCE = 10000
(0 => aim permanently "blocked"), *_INDOOR/MOVE_DISTANCE = 1, SPRINT_BLOCK_TIME = 0xffffffff,
VEHICLE_RELATIVE_* = 1. Every *_CAMERA_FOV defaults to an ABSOLUTE 55 in BR1315, whereas 2016
stores 0 ("no override") or a negative ADS delta - sending FOV 0 / -6.5 wrecked the view on aim;
the builder now rebases them to 55 + delta. Re-validated: fire modes 9013/9013, weapons 1048/1048.

Single source of truth for appearance = state/preview-outfit-<characterId>.json:
- Worn models: outfit1315.resolve() for BOTH the lobby Equipment and the zone Equipment.
- Weapons: a skin is its own ITEM DEFINITION (AR-15 10 -> 4073, AK-47 2229 -> 5454, shotgun
  1374 -> 6602 Riot model, Magnum 1718 -> 20000; same PARAM1 weapon definition and ITEM_CLASS).
  weapons1315.plan() issues the skin's definition in ItemAdd, Equipment and the loadout record.
- saveSelection re-inserts the prototype so the NEWEST menu choice wins a contested slot.

## Server infrastructure: why input spam overloaded it (2026-09-17 night)

Node runs the gateway on one thread. The launcher logged with `console.log` + `fs.appendFileSync`
for EVERY packet and forced `DEBUG=LoginServer,SOEServer`, so the SOE layer also printed a line
per physical packet. Both block on Windows; while printing, the process cannot ack SOE packets.
More input -> more packets -> more blocking -> late acks -> the client treats the link as dead.

- server-log1315.cjs: buffered write stream; per-packet events (world-packet, position samples,
  login packets) are counted and written as one `traffic` line per 5 s; console capped at 40
  lines/s. `Z1BR_VERBOSE=1` writes every packet line to the file again; `Z1BR_DEBUG=1` re-enables
  the SOE transport debug output. Use them only when tracing.
- packet-gate1315.cjs: `parse()` decodes a client packet ONCE for all six runtimes (was six
  native parses + JSON.parse per packet); `limiter()` is a per-connection token bucket.
- Weapon switch: repeat of the current slot ignored, bursts collapse to the newest request, the
  deferred reply spends a token too (4/s, burst 2), packets built once per connection, timers
  owned by the runtime and cleared on close (a deferred reply used to fire at a dead connection).
  Admin commands 5/s; diagnostic captures 20/s per connection.
- Static packets built once per process: material catalogue (547 KB, ~40 ms), skin inventory,
  WeaponDefinitions, LZ4-packed settings table.
- stress1315.cjs (`node stress1315.cjs [players] [seconds]`), 100 players mashing weapon keys +
  position stream: legacy logger 3.5k packets/s, event-loop stall mean 141 ms; now ~203k
  packets/s, mean 2.4 ms / p99 3.9 ms, outbound 350 KB/s instead of 3.9 MB/s.
  Caveat: in-memory transport. It proves the gateway pipeline, not the UDP/SOE layer or the
  per-spawn cost (~590 KB per player, dominated by the material catalogue).

## What the character wears: the `worn` record

preview-outfit-<id>.json `skins` holds one skin per PROTOTYPE and several prototypes share an
equip slot (3 shoes, 2 chest items, 3 backpacks were all saved). File order therefore dressed
the zone character in arbitrary items while the lobby editor randomised among them
(PreviewSkinItemCollectionWithRandomizedSkinItems). `worn` = { equipSlot: [prototype, item] },
set by the newest pick for that slot. outfit1315.resolve() dresses lobby and zone from it, and
wornSelections() hands the editor only the worn prototype per slot so nothing is randomised.
Files without `worn` migrate from explicit picks only (entries differing from DEFAULT_SKINS).

## Custom skin library (2026-09-17 night)

A devhub `build/skins` output must never be installed as-is: its ClientItemDefinitions / Images /
ImageSets / ImageSetMappings / ActorModelMaterialDefinitions are WHOLE tables built from stock
data (installing the pack deletes the 36 custom rows already in the client - the wardrobe the
saved character wears), and every build renumbers from 20000 / 30000 / 50000 / 9001 (the Golden
Pumpkin Helmet arrived as item 20000 = the installed Lightning Magnum, whose build was gone).

custom-skins1315.py is a permanent library (outputs/z1br-local/custom-skins/<key>/ + registry.json):
`--import-build <dir>` copies each skin's own rows, icon and effects under its Skin_Custom_* key and
allocates ids ONCE (index k: item 20200+2k / recipe 20201+2k, conversion number 60+k, image set
30100+k, images 50100+8k, effects 9100+8k, shader group 40001+k); `--recover-magnum <client>` rebuilt
the Magnum entry from the installed pack + install manifest (keeps 20000/20001/30000/9001/40001).
custom-wardrobe1315.register() now loops the library (collision checks, rig validation, native
pattern-tint group per skin, remapped effects) instead of accepting exactly one Magnum manifest.
Menu category = the builder's base item if it sits in exactly one conversion input group, else an
item sharing the actor model, else CATEGORY_PROTOTYPE (pump shotgun -> 1374: BR1315's shotgun
category ships the Riot model, the skin keeps Weapons_PumpShotgun01_3P.adr).
Installed: 20202 Golden Pumpkin Helmet (proto 4951), 20204 Blood Shotgun (1374), 20206 Lightning
M40A3 (1373), 20208 GIRL AR (4110). Rebuild: README patch-preview-assets command (now without
needing --custom-skins; pass it only to import a new devhub build), then apply-preview-update.cjs.

### Custom skins: category follows the MODEL; display text (2026-09-17 late)

The Golden Pumpkin Helmet did not show up where expected: the devhub built it on base item 4951,
a Face-slot BANDANA (class 25040, slot 28, conversion group 18), so it was filed under bandanas
and worn on the face slot. The game's own pumpkin masks (2748, 3739) are Head slot 1, class 25000,
group 4. prototype_for() now trusts the base item only when it carries the skin's model (or
nothing shares the model); otherwise the category comes from an item sharing the actor model,
compared gender-blind (tables spell it Survivormale_ / SurvivorFemale_ / <gender>).
Display text lives in custom-skins/registry.json (`display.name`, `display.description`) so a
re-import keeps it: `python custom-skins1315.py --set-display <key part> --name .. --description ..`.
The description becomes label 910000+itemId, used for the recipe DESCRIPTION_ID and the
ItemSourceLookup SOURCE_DESCRIPTION_ID (the line under the name). "Ultra Rare" in the shown name
sets RARITY 8.

### Custom skins: second devhub build, supersede (2026-09-17 late)

Build of 6: pumpkin / shotgun / GIRL AR unchanged (same keys -> same ids), plus Golden Ape Helmet
(20210, proto 3631 head masks), Golden Pumpkin Helmet v2 (20212, proto 2748) and
`Skin_Custom_LightningM40A3Rare_2559fbaf58df`. The latter is the installed M40 renamed in the
devhub: effect parameters, icon bytes and colours are identical, only the name - hence the key -
changed. `custom-skins1315.py --supersede OLD NEW` moves the registry entry to the new key (same
ids, same display text, old files parked in custom-skins/_retired/) so a rename there neither
lists the skin twice nor orphans saved outfits. Check for this before importing a build whose
manifest drops a key the library already holds. Display text set by the user wins over the
devhub name (M40 stays "Lightning M40A3 - Ultra Rare" / "Electric Crate").

### Custom skins with their OWN model (2026-09-17 late)

"The pumpkin helmet only partially works": the devhub look = three pattern-tint regions + an
animated effect. Pattern tint needs a paint mask and SurvivorMale_Head_PumpkinMask_PM.dds does
not exist; the stock colour map is GREYSCALE (the game tints it orange at runtime). So only the
effect showed, over the stock look. custom-skin-models1315.py `fork` builds a separate asset set
per skin in custom-skins/_models/<key>/ (recorded as registry `model`): own male+female .adr, own
copies of both LOD .dme and the four .dma, own _C/_N/_S textures. .dme and .dma embed texture
names, so the new token must keep the length (PumpkinMask -> PumpkinGold / PumpkinGld2) and rig,
weights and UVs carry over byte for byte. The _C map is baked: luminance -> metal ramp in region A
(pivot 0.80 because the source is bright), region B for gums/eye glow, region C for the stem
island (x<195,y<105); the packed _S map is the mask (teeth ~white, eye glow in blue = emissive).
Output DDS is uncompressed A8R8G8B8 with mips (the engine already ships uncompressed grey.dds).
register() adds the files to the pack, points the item at the forked actor and uses the neutral
shader group 40000 (no tint fights the bake); the animated effect is kept.
Items: 20202 -> Survivor<gender>_Head_Mask_PumpkinGold.adr, 20212 -> ..._PumpkinGoldV2.adr.
Re-fork: python custom-skin-models1315.py <key> --model-token X --texture-token <same length>.

### Why the forked pumpkin rendered white, and the shotgun's real fix (2026-09-17 late)

Three separate faults, all now fixed:

1. TEXTURE FORMAT. ddsutil.write_dds_bgra emits uncompressed A8R8G8B8; every stock character map is
   DXT1/DXT5 (only 1x1 helpers like grey.dds are uncompressed). The engine did not load the 1.4 MB
   uncompressed map, so the mask drew near-white with only the normal map's relief - exactly the
   pale cream helmet in game. custom-skin-models1315.py now has a DXT1 encoder (bounding-box
   endpoints with inset, four-colour mode forced so nothing turns transparent, box-filtered mips)
   and REUSES THE STOCK FILE'S 128-BYTE HEADER, then asserts the result is the same byte length as
   the file it replaces - 174904 for the 512x512 10-mip pumpkin map, so the format cannot drift.
2. NAME DUPLICATION. The customise screen appends the rarity label itself ("... - Ultra Rare" in
   yellow), so a name ending in the tier read "Golden Pumpkin Helmet v2 - Ultra Rare - Ultra Rare".
   Display names now carry no tier; `--rarity` stores it instead (ItemRarity.txt: 8 = yellow/gold,
   which the screen prints as Ultra Rare) and it lands on the RECIPE row, not the reward.
3. BLOOD SHOTGUN. It was registered on Weapons_PumpShotgun01_3P.adr, the Just Survive model, which
   has NO paint mask - so the pattern tint and the animated effect (9007: Multiscroll, brightness2
   6.0, tint1 alpha 6.0, maskSelector 0 0 1 0 = the mask's blue channel) had nothing to sit on and
   the skin could not glow. BR1315's shotgun is Weapons_RiotShotgun_3P.adr and it ships
   Weapons_RiotShotgun_PM.dds, so MODEL_SUBSTITUTE now maps the pump actor to the Riot one and the
   skin works through the game's own material system - no fork needed.

### The forked helmets: what "incomplete" actually was (2026-09-17 late)

The gold pumpkin came out blown white and the v2 near black. Neither was the texture: both baked
maps are the same gold. The cause was the devhub's ANIMATED OVERLAY. Its maskTexture is
white_square.dds, so it covers the whole model and buries the baked texture underneath -
brightness1 31.89 on v1 washed it to white, 4.2 over a dark gradient on v2 left it almost black.
The game's own Showdown Gold AR-15 (item 2788, the look asked for) ships MATERIAL EFFECT 0 and
does everything through shader-group tint layers: BaseTintA/B, TilingTint (Cloud_01_TT.dds, gold
shadow/midtone/highlight), DecalTint (ShowdownFree_01_DT.dds), PunchThroughDecal. Those layers are
driven by the paint mask, which neither the pumpkin nor the ape mask has - so for a forked skin the
equivalent is the baked texture plus NO effect, which is what register() now issues (effect 0
whenever the skin has its own model). The Golden Ape Helmet had the same defect and is now forked
too, with a generic whole-surface baker (--bake metal).

Baking a recolour that keeps the artwork's detail took three attempts, all recorded in the code:
a fixed brightness threshold left the ape cream (most of its fur sat above it); ranking pixels
against each other flattened the fur into bands; what works is a plain tint - each pixel is the
chosen colour scaled by that pixel's own luminance, normalised so the 90th percentile of the
artwork lands on the colour, with channel overflow spilling sideways so hot spots bloom pale
instead of clipping. Detail is preserved exactly because the scale is per pixel.

### The forked helmets were black because of an EMPTY shader group (2026-09-17 late)

After the animated overlay was removed the helmets went pitch black, which finally showed what was
wrong all along: the BASE was always black and the overlay was the only thing being drawn (white at
brightness1 31.89, near black at 4.2). It was never the texture or the DXT1 format.

register() gave forked items shader_group 40000, the placeholder the recovered wearables use -
and group 40000 has ZERO parameters. A material with no shader parameters renders black. (The
Watermelon Helmet was already special-cased to a real group, 2718, for the same reason.)
A forked skin now INHERITS ITS DONOR'S GROUP, taken from the appearance template by prototype item
first and by donor model second: pumpkin 815, ape 782. Both groups leave ShowDecalTint and
ShowTilingTint off, so nothing tints over the baked map. donor_group() only accepts a group that
actually carries parameters, so an empty one can never be selected again.

### Forked helmets, continued: two more real faults (2026-09-17 night)

After the empty-group fix the pumpkins showed STOCK colours and the ape showed a pale broken mask.
Everything in the data chain was verified correct at this point - the installed pack holds the
forked .adr/.dme/.dma/.dds, every internal reference points at the forked names, Models.txt has the
new model ids with the right genders, and dynamic-appearance.bin carries a record per gender for
each forked item. The custom ICONS in the same pack render in the UI, so new assets in the preview
pack do load. Two genuine faults were found and fixed on top of that:

* THE INHERITED GROUP CAN CARRY LAYERS OF ITS OWN. The ape's only appearance group (782) enables
  ShowDecalTint and PunchThroughDecal with KotKSull_01_DT.dds, so inheriting it stamps a skull
  decal over the mask and punches through it. A forked skin now gets its OWN group: a copy of the
  donor's parameters with every BOOLEAN_DEFAULT forced false, so no decal or tint layer is painted
  over the baked texture. Pumpkin 815 was already neutral, the ape's was not.
* THE COLOUR MAP IS NO LONGER RE-ENCODED. recolour_dxt1() rewrites ONLY the two RGB565 endpoint
  colours in each DXT1 block of the stock file and leaves every 2-bit index untouched, so the
  artwork's detail, mip chain and file layout are exactly as shipped and the result is a file the
  engine already accepts - the compressor is no longer something this project has to get right.
  When a recolour inverts an endpoint pair the endpoints are swapped and the indices XORed with
  0x55555555 (which swaps each index within its pair, in both DXT1 modes); a block that shipped
  with equal endpoints keeps them equal so index 3 never becomes transparent.

## Verifying the character against the installed client (2026-09-18)

The character a player builds only survives into every mode if four independent things agree,
per gender. Any one of them missing makes the client fall back silently, which in game reads as
"my skin did not carry over":

1. the actor (`.adr`) named in the Equipment attachment exists, with every mesh, palette and
   texture it references;
2. `Models.txt` has a row for that actor with the right `GENDER`, so it has a model id at all;
3. `dynamic-appearance.bin` has an `ITEM_APPEARANCE` record for (item, model, gender) - that
   record is what binds the shader parameter group, and without it the mesh draws untinted;
4. `ClientItemDefinitions` agrees the item wears that model in that slot.

`installed-assets1315.cjs` indexes every `.pack2` under the client's `PackFileDir` (68 archives,
74052 assets) by CRC-64 of the uppercased name and follows an actor's references down to its
textures. `verify-appearance1315.cjs` resolves what the server would send for the saved character
and checks all four links, then compares the lobby and gameplay dressings. `node
verify-appearance1315.cjs` prints the report and exits non-zero on any problem.

Result for the saved character: 0 problems. The forked Golden Pumpkin helmet resolves
`SurvivorFemale_Head_Mask_PumpkinGold.adr` -> model 30123 -> shader group 40002, with the female
actor sharing the male LOD meshes exactly as the stock pumpkin does, and group 40002 carrying no
stock texture override. The asset chain is therefore not the cause of any remaining colour issue.

## The body under the clothes: head, hair and skin tone (2026-09-18)

Character creation sends `headId`, `hairId`, `skinToneId` and `gender`, and those four numbers are
the only record of what the player built. Two of them were not being honoured.

- **Heads.** `HeadTypes.txt` holds eight faces, not four. The fixed four-entry map in
  `world1315.playerData` sent an empty head string for ids 5-8 - a different character from the
  one that was created. `identity1315.headActor` reads the table instead, and falls back to this
  gender's first face rather than to nothing.
- **Hair.** `HairMappings.txt` maps id -> `NAME_ID`, `GENDER`, `ITEM_ID`, but the hair items
  (3512-3520) carry no `MODEL_NAME` and have no appearance record, so the actor cannot be read off
  the item. The localised label names it exactly: "Female Short Bun" is
  `SurvivorFemale_Hair_ShortBun.adr`. That rule resolves all eight mappings against `Models.txt`,
  and "Male Bald" correctly resolves to no model. Previously `starterAttachments` hardcoded
  `Hair_ShortBun` for female and gave male characters no hair at all, so every male character was
  bald whatever they picked.
- **Skin tone.** `SkinTones.txt` maps the creation id (1-8) to a shader parameter group. This
  client's create packet already sends the group (664 for this account), so `skinToneGroup`
  accepts either and returns the group.

`identity1315.cjs` owns all three. The locale key is Jenkins `lookup2('Global.Text.<id>')`, ported
from `z1br-tools/localization.py` and checked against it on tails of every length.

## One body in every mode (2026-09-18)

Three paths dress the player, and all three now dress it the same way:

- lobby - `menu-scene1315.cjs` -> `outfit1315.resolve` over `starterAttachments`;
- armed gameplay spawn - `weapons1315.handPackets` -> the same call, plus the held weapon in
  equipment slot 7;
- unarmed gameplay spawn (`state/combat-strategy.json` `{"weapons":false}`) - this branch sent
  `equipment(character)` with no wardrobe at all, so the player spawned in starter clothing. Fixed.

`identity1315.test.cjs` asserts the lobby packet and the gameplay packet built without a held
weapon are byte-identical, so no mode can quietly put a different body on screen.

Still open: the character-select list (`characters16.characterPayload`) sends two empty arrays
after `hairId`, which are most likely the select screen's equipment and loadout preview. Their
element layout is not recovered, so the select screen shows the base body rather than the
wardrobe. Guessing the layout risks the one screen that currently works; recovering it from
RVA 0x1379720 is the next step if that screen matters.

## The packet registry decodes (2026-09-18)

`packet-registry1315.json` holds 1094 entries extracted from the client's own registration table,
and its `registryId` was treated as opaque. It is not. The dword packs the two wire bytes:

    bits 24-31   subtype byte
    bits  8-15   family byte

so `0x0f009b00` is family 0x9b subtype 0x0f. Cross-checked against every family previously
recovered by hand: 0x9b `cPacketIdItemsBase`, 0x84 `cPacketIdEquipmentBase`, 0x76
`cPacketIdLoadoutsBase`, 0x11 `cPacketIdClientUpdateBase`, 0x06 `cPacketIdChatBase`, 0x0f
`cPacketIdCharacterBase`. `0x84` subtype 1 comes out as
`Equipment::cEquipmentPacketIdSetCharacterEquipment`, which is exactly what `equipment1315.cjs`
sends. Names are not layouts - this says what to look for, not what the fields are.

`packet-names1315.cjs` exposes it (`node packet-names1315.cjs 72` lists a family, or pass a hex
payload). `combat-report1315.cjs` reads a session log and prints what the client asked for, what
the server answered and the client's own complaints. The world dispatcher now names captured
requests and emits a 15-second `client-request-census`.

Unanswered in the combat zone, from the 2026-09-18 18:28 session:
`cPacketIdWeaponBase` x26, `cCharacterPacketIdWeaponStance` x18,
`Items::cItemPacketIdRequestUseItem` x9, `cPacketIdProximateItemBase` x2,
`cCharacterPacketIdLocalPlayerAppObjTerrainDataId` x3.

The client's own logs under `work/z1br-client/Logs/local-test/` are the fastest confirmation:
`ClientItemUseOptionError.log` shows `TryExpirePendingClientItemUseData, expired, itemId=7148,
itemUseOption=142/7/113` - the Magnum being dragged, unloaded and dropped with no reply.
`ItemUseOptions.txt` names those: 142 `DragAndDropItem`, 7 `UnloadWeapon`, 113 `DropItem`.
`H1Z1 PlayClient (Live).log` ends `Regular Shutdown likely from the close button ... reason AltF4`,
which is the Exit button doing nothing.

Not causes, checked and cleared: `PracticeZone.map` is absent from every H1Z1 archive ever shipped
(the working LoginZone logs the identical `.map`/`.odd`/`.cob` triple), and the HTTP 404s are the
MOTD news service hitting `127.0.0.1:8090/query`, which the gateway does not route - cosmetic.

## BR1315 has no containers (2026-09-18)

`ContainerSlotDefinitions.txt` is header-only, `ContainerDefinitions.txt` keeps a single column
(`MAX_BULK`), and the 1094-entry registry has no container packet at all. The inventory is:

1. a flat item list - every item arrives as `ClientUpdate.ItemAdd`, and header field +0x1c is the
   loadout slot id, `0` meaning loose in the inventory;
2. `Loadout.SetLoadoutSlots` binding slot -> item -> GUID, with all slot metadata (name, icon,
   display index, accepted classes) read by the client from its own `LoadoutSlots.txt`;
3. `ClientUpdate.BulkUpdated | u64 character | u32 used | u32 capacity` - the entire capacity model.

Capacity is not a number the server invents: it is the sum of `ContainerDefinitions.MAX_BULK` over
the `EquippableContainer` items the player has equipped. The spawn therefore now issues them.

Loadout 3 (survivor), from `LoadoutSlots.txt` / `LoadoutSlotItemClasses.txt`: 1 Primary, 3
Secondary, 4 Tertiary, 7 fists (classes 25006/25044), 25 Belt (25013), 40/41 Medical (25054 only),
43 base inventory (25068 only, auto-equip, invisible). The gun slots 1/3/4 were already correct.

What the spawn sends now, all cross-checked against the installed tables by `loadout1315.test.cjs`:

- item 3156 "Inventory" in slot 43 - container 117, 100 bulk, the auto-equipped base;
- item 5014 "Large Waist Pack" in slot 25 - container 142, 2800 bulk. Chosen because its
  `PASSIVE_EQUIP_SLOT_ID` is 0, so it adds storage without competing with the worn backpack model;
- Bandage 2202 and Purified Water 2358 in slots 40/41. Both share weapon definition 1403 (clip 1,
  fire group 55, two modes), so they use the verified weapon sub-data shape;
- `BulkUpdated` with the real numbers: used 1630, capacity 2900. It used to say `0 / 2000`, and
  2000 was container 3's `MAX_BULK` - container 3 belongs to the Campfire;
- the weapons not in hand holstered on the body. `EquipSlotItemClasses` allows class 25036 in
  equipment slots 76/77/80 and class 4096 in 78/79/81; `EquipmentSlotDefinitions` names them
  `R_LongWeapon_1..3` and `R_ShortWeapon_1..3`. A weapon loose in the inventory hangs nowhere.

`weapon-definitions1315.bin` now carries every weapon definition used by the local item table,
rebuilt from the recovered BR layouts and the 2016/17 server values. The preview pack applies the
same legacy actor/core-value mapping to stock and custom weapon rows, so the customization screen,
loadout Equipment and weapon reference data agree. The prior compact payload is kept beside it as
`.before-consumables`.

Item 1374 is "Riot Shotgun" in `ClientItemDefinitions`, not a pump-action - the pump variant of the
same weapon definition is item 1734. The label and the attached model now say so, which also
matches the Blood Shotgun skin already chosen in the wardrobe.

Still unanswered, and still the reason the HUD inventory does nothing: `Items.RequestUseItem`.

## The Exit button and the dead inventory (2026-09-18)

**Exit** is `Command.StartLogoutRequest`, family 0x09 subtype 0x4c, captured as `094c000000`. It
was in the session logs the whole time: family 0x09 is routed to the admin console, which saw an
unrecognised command hash and dropped it. Writer 0x140f325be inside 0x140f32510, reached from the
UI bindings 0x1416b3160 / 0x1416b3270, both of which fire `EVENT_PLAYER_EXITED_MATCH` first.

Two replies end the session:

    ClientUpdate.StartTimer            11 2c 00 | u32 stringId | u32 timeMs | u32 length + utf8
    ClientUpdate.CompleteLogoutProcess 11 2d 00 | u8                          (exactly 4 bytes)

StartTimer: case 0x140efabf3, reader 0x140e4d010, fields at 0x140e4d0bb / 0x140e4d0d4 /
0x140e4d0f2; r9d = 0 means the length must be exact. CompleteLogoutProcess: case 0x140efacd9,
reader 0x140e4c170, bool at 0x140e4c214, rejecting both trailing bytes and truncation.

Two caveats, both recorded rather than papered over. The 2016 schema for CompleteLogoutProcess has
NO fields - BR1315 added that bool and its meaning is not recovered, so it defaults to 0 and lives
in `state/combat-strategy.json` (`completeFlag`) where it can be flipped in a restart. And
0x140efad20 requires a live login-server object; without one the client logs "Could not return to
character select, not using login server" and takes run-state 0x23 instead of 0x1d. This client
drops its LoginUdp connection on reaching the lobby, so the exit may still fail after being
answered correctly; `logout-completed` is logged so the next run says which case it is.
`exitTimerMs` defaults to 10000, the game's own leave-match countdown.

**The inventory** is `Items.RequestUseItem`, `9b 2c`. Layout from reader 0x141134f60:

    +0  u8   0x9b            +14  u64  guid
    +1  u8   0x2c            +22  u64  guid
    +2  u32  direction: 1 request, 2 response      +30  u64  guid
    +6  u32  result, <= 0x3a, 0 = success          +38  u64  item GUID
    +10 u32  item use option                       +46  u8   non-zero skips the collections

The reply is the request turned around: direction 2, result 0, the same option and all four guids,
flag non-zero - 47 bytes. Checks at 0x14113cadf..0x14113cb5e; the pending use is then cleared by
0x14113f780 keyed on the item GUID at +0x48. Without it,
`ClientItemUseManager::TryExpirePendingClientItemUseData` (0x1411425da) discards the interaction
after 1000 ms (`cmp ecx,0x3e8` at 0x14114261b), which is every drag, equip, unload and drop doing
nothing.

The captured request decodes to option 142 `DragAndDropItem` on item GUID 0x7200000000000004 - the
fourth weapon the spawn issues, the Magnum - matching `itemId=7148` in the client's own
`ClientItemUseOptionError.log`. Three independent sources agree.

Half done, deliberately: the 14 trailing bytes of the request must carry the drag destination and
are not decoded, so the server acknowledges the interaction but cannot yet move the item. Every
request is logged with its tail so that decode comes from captures rather than guesswork.

## Other layouts recovered, not yet implemented (2026-09-18)

- **Family 0x72 envelope** (handler 0x140f019a0): `72 | u32 gameTime | u8 subtype | fields`. The 26
  unanswered sends were `1f MultiWeapon` wrapping `1 FireStateUpdate` - weapon state traffic, not
  inventory. The client accepts only 08, 0b, 0f, 11, 12, 13, 14, 15, 19, 1b, 1c, 1e, 24, 25, 26, 2c
  inbound (index table 0xf026a8): **MultiWeapon is not accepted inbound**, so weapon packets must be
  sent one at a time. `Fire`, `ProjectileHitReport`, `ReloadRequest` and `AimBlockedNotify` have no
  client reader at all - they are client-to-server only, and their layouts can only come from
  captures.
- **Weapon.Reload** (the reply that ends "weapon is busy"), reader 0x140e2e290, 34 bytes:
  `72 | u32 gameTime | 08 | u64 weaponGuid | u32 | u32 | u32 | u64`. The five fields line up with
  2016's `{weaponGuid, weaponProjectileCount, ammoCount, inventoryAmmoCount, currentReloadCount}`.
- **Family 0xe4 `cPacketIdProximateItemBase`** is the loot/inventory panel, not a pickup list.
  `e4 04 | u8` is `EnableProximateItemUpdates` - 1 opens the panel, 0 closes it. The client accepts
  subtypes 1, 2, 3 and 5 inbound (0x1411ac678). `e4 05` takes no payload at all and closes the
  panel; `e4 01` is `e4 01 | u64 objectGuid | u32 blobLen | blob`. 02 (full list) and 03
  (incremental) are not decoded, which is why the panel still has nothing to show.
- **`0f 20 WeaponStance`** has no inbound handler (index 27 is the default stub at 0x140ef6993) -
  it is a one-way notification and needs no reply, only relaying to other players. Worth noting the
  character guid the client sends is 0.
- **`0f 64 LocalPlayerAppObjTerrainDataId`** is handled inbound (0x140ef6590) but nothing waits on
  a response. Lowest priority.

## Porting onto h1emu: ClientProtocol_1315 (2026-09-18)

The decision: stop hand-writing the game one packet at a time and run h1emu's ZoneServer2016 game
logic against this client instead. The numbers that make it worth it - `local-test-h1z1` holds
65,267 lines of game logic across 116 files (loot, containers, damage, gas, vehicles, match flow)
and the whole of it reaches the client through only **98 distinct packet names**. `h1z1protocol.ts`
is a switch on protocol name that loads a schema directory per version, so a third version is the
designed extension point, not a fork.

What is NOT reusable is the wire format. Same packet names, different bytes. Confirmed again while
doing this: `ClientUpdate.CompleteLogoutProcess` has no fields in 1080 and one bool in 1315, and
1080's `parseItemRequestSubData` needs 25 bytes where a 1315 capture has 13.

Added `src/packets/ClientProtocol/ClientProtocol_1315/` and registered the case in
`h1z1protocol.ts`. `weaponOpcode` is 0x72, verified. `PlayerUpdateManagedPositionOpcode`,
`VehicleCollisionOpcode` and `VehicleDimissOpcode` are set to **0 meaning "not recovered"** rather
than inheriting the 2016 values - sending a 2016 opcode to this client fails hard, so unset is
safer than wrong.

**The rule for this table: a packet goes in only once it serialises to exactly the bytes one of our
own writers produces**, and those writers are the ones the client has already accepted live.
`protocol1315-port.test.cjs` enforces it. A packet that is absent throws at send time, which is the
signal to recover it; padding the table out with 2016 shapes is how the client gets killed.

Two things learned building it, both now encoded:

- **Subtype width is per family.** 0x11 uses a u16 subtype so its opcodes are three bytes
  (`11 2c 00` = 0x112c00); 0x9b, 0x0f, 0x72 and 0xe4 use a u8 so theirs are two (`9b 2c` = 0x9b2c).
  Registering RequestUseItem as 0x9b2c00 put a stray zero byte ahead of the payload.
- **h1emu's `uint64string` takes a 0x-prefixed hex string**, not a decimal one. A decimal string is
  parsed as hex and silently produces the wrong guid.
- The weapon family is an envelope (`72 | u32 gameTime | u8 subtype | fields`), which is exactly the
  shape 1080 models with `parseWeaponPacket` and a nested table. `Weapon.Reload` therefore lives in
  `weaponSubPackets` keyed by subtype 0x08, never in the flat table.

Ported and byte-verified so far: `ClientUpdate.StartTimer`, `ClientUpdate.CompleteLogoutProcess`,
`ClientUpdate.BulkUpdated`, `Items.RequestUseItem`, plus `Command.StartLogoutRequest`,
`ProximateItem.EnableUpdates`/`CloseInventory` as inbound markers and `Weapon.Reload` in the nested
table.

Next: the bootstrap sequence (InitializationParameters, SendZoneDetails, SendSelfToClient,
GameTimeSync, ProfileDefinitions, ClientBeginZoning, DoneSendingPreloadCharacters,
ZoneDoneSendingInitialData) - all already byte-exact in `world1315.cjs`, so porting them is
transcription plus the round-trip check, and it is what lets ZoneServer2016 bring this client to a
playable zone.

## Reload, and the envelope that hid it (2026-09-18)

"Reload breaks the weapon" is literal: the client sends a reload request, gets no answer, and the
weapon stays pending for good - it will not fire and will not reload again.

The request was invisible in the capture logs because the client nests it inside a MultiWeapon
envelope, so the outer subtype reads 0x1f and the real one is a packet deeper. Unwrapping the
0x72 captures from real sessions gives what the client is actually sending:

    0x01 FireStateUpdate        x38   72 4d580000 01 0100000000000072 110000000000000000
    0x0c SwitchFireModeRequest  x22   72 0f690000 0c 0100000000000072 00010000
    0x07 ReloadRequest          x7    72 366d0000 07 0100000000000072
    0x27 AimBlockedNotify       x2    72 a86f0000 27 0100000000000072 01

`0x7200000000000001` is the guid this server issues for the first loadout weapon, which anchors
the guid field and its position. ReloadRequest is 13 bytes and carries nothing but that guid.

Answered with the already-verified `Weapon.Reload` (subtype 0x08, reader 0x140e2e290, 34 bytes
with the envelope). `weapon-runtime1315.cjs` keeps a real ammo model - magazines seeded from the
weapon definitions' clip sizes and reserve pools from the spawn ammunition - so a reload moves
actual rounds and stops at the clip size or when the reserve runs out, rather than refilling from
nowhere. MultiWeapon is not accepted inbound by this client, so replies go one at a time.

`SwitchFireModeRequest` x22 is also unanswered and is now logged rather than dropped; no reply
layout for it is recovered, and this client does not forgive a guessed one.

## Why "the assets must be wrong" is the wrong diagnosis (2026-09-18)

Worth writing down because it keeps coming up. The pack2 files DO carry a great deal of gameplay
data and this project leans on it constantly - `ClientItemDefinitions`, `LoadoutSlots`,
`LoadoutSlotItemClasses`, `ContainerDefinitions`, `EquipSlotItemClasses`, `ItemUseOptions`,
`Models.txt`, `HairMappings`, `HeadTypes`, `SkinTones`, `Resources.txt`, `MoveInfo.txt`. Nearly
every correct number in this server was read out of a pack.

What the packs do not contain is the simulation. The client is server-authoritative: it will not
reload, sprint, fire or move an item because an asset says so - it asks the server and waits. The
asset set here has been verified byte-identical to the shipping Steam install (74,052 assets, 0
differences, name sets identical in both directions), so "the assets are wrong" is already ruled
out by measurement. Reload was broken because a 13-byte request went unanswered, not because of
anything in a pack.

The corollary matters more: when something is broken, the first question is which request is going
unanswered. `combat-report1315.cjs` and the `client-request-census` exist to answer exactly that.

## Sprint: the resource packets were never sent (2026-09-18)

`Resources.txt` in the installed packs defines `ResourceTypeStamina` as resource type 6 (id 6:
initial 600, max 600; id 70: initial 100, max 100) and `ResourceTypeHealth` as type 1 (id 1:
10000/10000). `MoveInfo.txt` carries 91 movement rows with per-medium speed and acceleration.

Family **0x7d** is `cPacketIdResourceEventBase`:

    0x01 Resources::cResourceEventPacketIdSetCharacterResources
    0x02 Resources::cResourceEventPacketIdSetCharacterResource
    0x03 Resources::cResourceEventPacketIdUpdateCharacterResource
    0x04 Resources::cResourceEventPacketIdRemoveCharacterResource

This server has never sent family 0x7d at all. `stats1315.cjs` already recorded that the stamina
speed modifiers stay at 1.0 until a stamina resource is sent - so with no resources there is no
stamina, and with no stamina there is no sprint. That is "unable to run", and health and the HUD
bars come from the same family.

In ClientProtocol_1080 this is one packet, `ResourceEvent` 0x8e00 in `base.ts`, whose
`variabletype8` sub-event 1 is `{characterId, characterResources array of {resourceType,
resourceData}}`. In 1315 the sub-event appears to have become the subtype byte. That is a
hypothesis to diff against the client's reader, not something to ship.

## How this shader colours a skin - measured, after getting it wrong twice (2026-09-18)

Two failed attempts, both from assuming instead of reading the shipped data:

1. Clone the donor group and switch every boolean off. The pumpkin then rendered dark maroon,
   because the donor's orange BaseTint ramp survived and multiplied the gold texture.
2. Set the ramp to 0 / 0.5 / 1 "identity". That made it worse - black - because the ramp is NOT a
   multiplier. It is a gradient that drives the colour, so greyscale stops repaint the model
   greyscale-to-black.

What the shipped groups actually show:

    group  skin                 BaseTintHighlightA     saturation  layers enabled
    815    stock pumpkin        0.826, 0.390, 0.000    0.83        (none)
    782    stock ape            0.136, 0.121, 0.163    0.04        PunchThroughDecal, ShowDecalTint
    261    Showdown Gold AR-15  0.067, 0.067, 0.067    0.00        + ShowTilingTint, DecalTintUsePlanarSide

So there are two ways a skin gets its colour, and which one a donor uses is decided by the
SATURATION of its ramp, not its brightness (the ape's ramp sums to 0.59, far from black, and is
still only shading):

- **Hued ramp** (pumpkin): the ramp is the colour. A recolour moves every stop to the new hue at
  its own original luminance, so the artist's tonal structure survives, and the donor's decal can
  be dropped because it would be artwork painted over the fork's own texture.
- **Grey ramp** (ape, and the Showdown Gold AR-15 the player named as the reference): the ramp is
  only shading and the colour comes from ShowDecalTint / ShowTilingTint. Touch nothing. Recolouring
  it would wash the whole model, and switching the layers off leaves a silhouette - which is
  exactly what "all helmets are pitch black" was.

`fork_group()` applies that rule. Result after rebuilding: the two gold pumpkins carry a gold ramp
at exactly the stock pumpkin's luminance (0.071 / 0.277 / 0.454 per stop), so they cannot render
darker than the stock helmet that is known to work; the gold ape is byte-identical to the stock ape
apart from its own textures.

The lesson worth keeping: every time this was "fixed" by reasoning about what a shader probably
does, it broke differently. The fix that held came from measuring three shipped groups and letting
them decide.

## Superseded: the first tint attempt (2026-09-18)

The Golden Pumpkin rendered dark maroon in the customisation screen while its icon was correctly
gold. The cause was in our own generated data, not in the model, the texture or the packet layer.

Measured, not guessed: the stock pumpkin's diffuse texture
`SurvivorMale_Head_PumpkinMask_C.dds` averages RGB (175, 166, 162) - effectively greyscale. Its
orange does not come from the texture at all. It comes from the shader group's tint ramp:

    BaseTintShadowA     0.135, 0.059, 0.000
    BaseTintMidtoneA    0.393, 0.234, 0.355
    BaseTintHighlightA  0.826, 0.390, 0.000     (and the same three for ...B)

Our forked texture `SurvivorMale_Head_PumpkinGold_C.dds` averages (165, 145, 102), so it IS gold.
But `custom-wardrobe1315.py` cloned the donor's whole group and only switched the BOOLEANS off -
the ramps came across untouched. Gold texture multiplied by a red-orange ramp renders maroon,
which is exactly what the screen showed.

`neutralise_tint()` now sets the six `BaseTint{Shadow,Midtone,Highlight}{A,B}` parameters of a
forked skin's group to the identity ramp - shadow (0,0,0), midtone (0.5,0.5,0.5), highlight
(1,1,1), alpha left alone. Those are not invented values: `DecalTint` and `TilingTint` in the very
same groups already ship with exactly that ramp, which is what a pass-through looks like in this
shader. The rule is the one the code comment already claimed but did not implement: a forked skin
carries its colours in its own texture and wants nothing applied on top.

Verified in the rebuilt `dynamic-appearance.bin`: groups 40002 (Golden Pumpkin), 40007 (v2) and
40006 (Golden Ape) all carry the identity ramp, while stock group 815 keeps its orange, untouched.

This fixes the CUSTOMISATION SCREEN, where appearance comes from the skin item collection. A
gameplay zone is a separate path - see the attachment appearance list above - and a forked skin
will stay wrong there until the Equipment attachment carries appearance data at all.

## The attachment's sixth u32 is the shader group (2026-09-18)

This is why clothing rendered white and the custom helmet black in a gameplay zone.

The attachment record's six u32s (reader 0x140e140a0, struct +0x180..+0x194) are, as far as they
are known: three unidentified, then equip slot (+0x18c), item id (+0x190), and
**SHADER_PARAMETER_GROUP_ID (+0x194)**. The server sent 0 for the last one, which is a real value
meaning "no parameters", so the mesh was drawn with no material at all.

How the client uses it, all verified in the image:

- The trailing list at struct +0x1a0 is NOT a shader parameter list. It is a `std::set<uint32>` -
  reader 0x140e33170 reads a u32 count then bare u32s into a red-black tree, and the empty test
  `cmp qword ptr [r9+0x1b0], 0` is `set.size()`. Each element is a **record id in
  dynamic-appearance.bin's first table**.
- 0x141082aa7 resolves those ids against the DynamicAppearanceDefinitions table (game+0x38ae8)
  using the character's Gender at [character+0x1ac0], and the record's +0x14 is the shader group.
- Both branches converge on the same virtual call with the same thirteen arguments. Exactly two
  differ: the model name (resolved record's model, or the attachment's own string) and the group
  (record's +0x14, or attachment +0x194 at 0x141082b64). **There is no fallback lookup from the
  item id** - an empty set means +0x194 is used verbatim.

So sending an empty set is fine and is what keeps the server in control of which actor is worn,
which a forked custom skin depends on; what was missing was the group. `appearance-groups1315.cjs`
resolves it from the same dynamic-appearance record the verifier already reports per slot, keyed
on (item, model, gender), and `equipment1315.writeAttachment` now sends it.

Weapons, props and anything that is not a body part are GENDER 0 in Models.txt, and records may
also be recorded against gender 0 meaning "any", so each lookup tries the character's gender and
then 0. An unknown lookup returns 0, which is exactly the previous behaviour rather than an
invented value.

Result for the saved character - every attachment now carries a real group where all were 0:
clothing 962/41/3428/1446/363/150/65, hair 153, the motorcycle helmet 3642, the holstered AK 2099
and shotgun 2643, and the AR-15 in hand 1244 (its skinned item 4073, so weapon skins colour too).

Cross-check `[from-1080]`: ClientProtocol_1080's `attachmentSchema` has four strings, five u32s and
an array of bare u32 named SHADER_PARAMETER_GROUP. 1315 appends a sixth u32 before that array. The
2016 element name is a misnomer - the elements are appearance record ids, not semantics.

## Reload: the sequence counter is what applies the ammo (2026-09-18)

The first reload implementation answered `Weapon.Reload` with a constant `currentReloadCount` of 0.
That is not enough, and the failure mode is exactly what was reported.

Consumer 0x1419847e0, against the weapon's own counter at +0x1a0:

- counter **>** weapon+0x1a0 - the apply path: `SetAmmoCount(slot, field@wire18)` at 0x1419848e8,
  then +0x198 = +0x1a0 = counter.
- counter **==** - applies the counts only if the weapon is already in a reload state
  (weapon+0x104 == 0x0b, or weapon+0xb8+0x4c in {0x0c, 0x0d}) AND the projectile field is non-zero.
- counter **<** - stale, ignored.

Meanwhile the busy bit is cleared unconditionally at 0x141984806. So a constant counter makes the
weapon *look* free while never receiving its rounds: dry fire, another ReloadRequest, forever -
and a HUD stuck at 0. The counter now increases per weapon per reload.

Field semantics, verified at the same consumer:

    wire 14  u32  projectile count, stored to weapon+0x18c on the equal-counter path only
    wire 18  u32  MAGAZINE after reload - compared with GetAmmoCount 0x142862aa0, written by
                  SetAmmoCount 0x14286a990
    wire 22  u32  reserve, stored to weapon+0x2e0
    wire 26  u64  the sequence counter

If the client disagrees with the magazine it answers with subtype 0x28 `AmmoCountAcknowledge`
{u64 guid, u32 clientCount, u32 serverCount}, now logged as `weapon-ammo-mismatch` - a free check
that the numbers are landing.

Also confirmed: of the reload-completing candidates, only 0x08 `Reload` and 0x0b `ReloadRejected`
have inbound handlers. 0x16 `ChamberRound` and 0x09 `ReloadInterrupt` are dropped by the client,
so neither is needed. `ReloadRejected` is `72 | u32 gameTime | 0b | u64 weaponGuid`, 14 bytes.

The request itself is capture-derived, not writer-derived: an exhaustive scan of every site that
writes 0x72 as the family word found subtypes 0x0c, 0x0d, 0x14, 0x16, 0x19, 0x1b, 0x1d, 0x20-0x22
and 0x28 but not 0x07, and parts of that path are obfuscated. 79 captured instances are identical:
`72 | u32 gameTime | 07 | u64 weaponGuid`, 14 bytes.

## Health and stamina: family 0x7d (2026-09-18)

Handler 0x1410f9550, world dispatcher case 0x140ef0d1d. All four subtypes accepted inbound.
Common header, 18 bytes, re-parsed identically by each sub-handler:

    u8 0x7d | u32 gameTime | u8 subtype | u64 characterId | u32 (clamped 0..300, consumer not
                                                                identified, send 0)

The 2016 `variabletype8` sub-event has become the subtype byte, and 1315 added that trailing u32.

`characterResourceData` (reader 0x140e159f0) is 91 bytes with an empty modifier map:

    u32 resourceId     key for FindClientResourceDefinition 0x1410f87e0 - the *ID column of
                       Resources.txt, which is what selects max value, regen and markers
    u32 resourceType   key of the character's per-resource map - the RESOURCE_TYPE column
    u32 count + count x {u32 key, f32, f32, u32}    modifier map, bucketed by key & 0xf
    u32 value | u32 previousValue
    f32, u32, f32, u32, u32 x3 | u64 x5 | u8 x3     (1315 has three trailing bytes; 2016 guesses two)

**The maximum is not on the wire.** GetMax (0x1410235b0) looks for modifier key 0x2c7cd6e6 and,
absent it, reads MAX_VALUE from the client's own Resources.txt row. So stamina sends only its
value and the client already knows the cap is 600.

The spawn now sends `0x01 SetCharacterResources` with health (id 1, type 1, 10000) and stamina
(id 6, type 6, 600). Everything past `previousValue` is left zero: those widths are verified but
their meanings are not, and h1emu's 2016 server leaves the equivalents zero with both working.

## Settled by experiment: the fork ramp must be FLAT (2026-09-18)

After three wrong answers reasoned out from the shipped data, one deliberate test settled it. Every
BaseTint stop of the forked pumpkins was forced to pure magenta (1, 0, 1) via
`state/skin-diagnostic.json`, and the helmet rendered vivid magenta in game with every bit of
carved detail - teeth, eyes, stem - intact.

That proves two things at once:

1. The BaseTint ramp DOES reach a forked model and DOES drive its colour. Custom group ids in the
   40000 range resolve correctly, the appearance record binds, and the attachment path is fine.
2. The shading does not come from the ramp. The normal map and the diffuse texture supply it,
   which is why a flat colour still looks like a carved pumpkin rather than a silhouette.

So the failure was the gradient, not the plumbing. A luminance-matched ramp inherits the donor's
near-black shadow stop (0.135, 0.059, 0.000), the model reads the dark end of it, and the result
collapses to black. Matching the donor's brightness curve was the mistake - that curve is built for
the donor's hue, not for a new one.

`fork_group()` now produces a FLAT ramp by default: all six stops set to the target hue, gold
(1.0, 0.78, 0.33). `recolour_ramp()` survives behind `ramped=True` for the case where a donor's
gradient really is wanted, and a test asserts the default is flat with no stop below 0.2, because a
dark stop is exactly what rendered black.

`state/skin-diagnostic.json` stays as the tool that answered this: `{"hue": [r, g, b], "flat":
true|false}` retints every fork in one rebuild. Deleting the file restores the default. When a
colour question comes up again, use it rather than reasoning about the shader - three careful
arguments from the data were all wrong, and one flat-colour test was decisive.

## The ramp shape: contrast without a black shadow (2026-09-18)

Flat gold rendered gold but smooth - the teeth and carved edges washed out. That is the other half
of what the magenta test showed: the tint REPLACES the diffuse texture's own light and dark, so a
single colour across all six stops removes the very variation that reads as definition. Magenta
looked detailed only because a zero green channel left enough contrast to see it.

So the ramp has to carry the contrast, but it must not be built from the donor's brightness curve -
that is what rendered black, because the stock pumpkin's curve is authored for orange and bottoms
out at (0.135, 0.059, 0.000).

`RAMP_SHAPE` anchors the highlight at the full hue and scales down from there:

    Shadow    0.30 x hue    (0.300, 0.234, 0.099)
    Midtone   0.65 x hue    (0.650, 0.507, 0.214)
    Highlight 1.00 x hue    (1.000, 0.780, 0.330)

The top is exactly as bright as the flat version that is known to render, and the bottom is a dark
gold that is nowhere near black. Both failures are asserted against in the tests: the highlight
must equal the full hue, the stops must increase, and the shadow's brightest channel must stay
above 0.25.

## The layer stack, for putting detail back on top

The forked groups carry the full set of overlay layers, currently all switched off with neutral
textures - which is what a blend layer looks like when it is doing nothing:

    DecalTint        white.dds      + ShowDecalTint, PunchThroughDecal, DecalTintUsePlanarSide
    TilingTint       norm.dds       + ShowTilingTint, TilingTintScale, TilingTintTranslucency
    TintWearCavity   white.dds      + UsePaintLayerWear
    TintGrunge       black.dds      + ShowWearGrunge
    PatternDetailBump detail_cube.dds + UseDetailBump

These are exactly the "top layer with multiply/overlay/screen" idea: a white texture is the
identity for a multiply-style layer and black is the identity for an additive one, which is why
the stock groups ship them neutral. If the shaped ramp alone does not bring the definition back,
the next step is to feed the mask's own detail into `TintGrunge` with `ShowWearGrunge` enabled, so
the carving multiplies over the tint rather than being replaced by it - the shipped Showdown Gold
AR-15 gets its whole look this way (group 261 enables ShowDecalTint, ShowTilingTint and
DecalTintUsePlanarSide over a near-black base ramp).

## Saturation, not hue, is what made it khaki (2026-09-18)

The shaped ramp brought the carving back but the mask read dull olive. The cause is that a tint is
scaled DOWN toward its shadow stop, and dimming a desaturated colour desaturates it further:
(1.0, 0.78, 0.33) has saturation 0.67, and at the 0.38 shadow stop that is (0.38, 0.30, 0.13) -
khaki. The stock pumpkin's orange is fully saturated (1.0, 0.47, 0.0), which is exactly why its
dark end stays a rich brown rather than mud.

GOLD is now (1.0, 0.66, 0.13), saturation 0.87, and RAMP_SHAPE's floor moved 0.30 -> 0.38 because
the mask reads heavily toward the shadow stop. Installed stops:

    Shadow    0.38 / 0.25 / 0.05
    Midtone   0.70 / 0.46 / 0.09
    Highlight 1.00 / 0.66 / 0.13

The test asserts the property rather than the triple - warm, and (red - blue) / red above 0.8 -
so the hue can be tuned without breaking it.

`tune-skin1315.py` exists so this does not need another round trip per attempt:

    python tune-skin1315.py #FFA818          set the hue, rebuild and install
    python tune-skin1315.py --flat #FFA818   one colour, no gradient (the diagnostic)
    python tune-skin1315.py --show           print the installed ramp
    python tune-skin1315.py --reset          back to the built-in gold

## The ramp shape belongs to the donor, not to me (2026-09-18)

Comparing the gold fork against the stock pumpkin side by side made the last piece obvious: stock
shows individual teeth, dark gaps, carved ridges; the fork was a smooth waxy blob. Same mesh (there
is only one pumpkin head model in this client, 10033/10034), byte-identical normals and specular,
and the recoloured diffuse has the same tonal range as stock (p1..p99 of 236 against 239). The only
difference left was the ramp.

    stock     shadow 0.135   midtone 0.393   highlight 0.826     falloff 0.16 / 0.48 / 1.0
    mine      shadow 0.380   midtone 0.700   highlight 1.000     falloff 0.38 / 0.70 / 1.0

Stock's shadow is nearly three times darker in relative terms. The recesses between the teeth map
to the shadow stop, so a shallow ramp never lets them darken and the carving disappears. Every
hand-picked shape was too shallow.

`donor_falloff()` now reads the shape off the donor - each stop's luminance normalised so the
brightest is 1.0 - and `shade_ramp` applies the target hue at those fractions, per A and B ramp
independently. The artist's tonal structure is preserved exactly and only the hue changes:

    Golden Pumpkin  shadow 0.156/0.103/0.020   midtone 0.609/0.402/0.079   highlight 1.000/0.660/0.130

The earlier deep-ramp attempt failed only because it was paired with a desaturated hue, which goes
khaki as it dims. Deep falloff plus saturated hue is the combination that matches stock.

## A shipped item that hardcodes one gender (2026-09-18)

Found because the player selected the stock Pumpkin Mask while comparing. Item 2748's MODEL_NAME is
literally `Survivormale_Head_Mask_Pumpkin.adr` - no `<gender>` placeholder - so a female character
was sent the MALE mask. Models.txt has no female row for that actor, so `groupFor` found nothing,
returned 0, and it rendered untinted; the female actor exists and was simply never referenced.

`outfit1315.forGender` now swaps a hardcoded `Survivormale_`/`Survivorfemale_` prefix to this
character's own when the client has that actor, and keeps the shipped name when it does not. The
verifier accepts that substitution rather than reporting it. This is not pumpkin-specific - any
shipped item with a hardcoded gender was silently dressing half the characters wrong.

## Recolouring the diffuse was the mistake all along (2026-09-18)

After the ramp was matched to the stock falloff and the helmet was STILL smooth and waxy where
stock shows individual teeth, everything measurable had been eliminated:

    mesh            one pumpkin head model exists in this client (10033/10034) - same one
    normals         SurvivorMale_Head_PumpkinMask_N.dds byte-identical in the fork
    specular        _S byte-identical
    diffuse range   p1..p99 236 against stock's 239
    diffuse detail  per-block endpoint contrast mean 90.5 against stock's 75.7 - HIGHER
    .adr            structurally identical, only the expected renames
    ramp            0.156 / 0.609 / 1.000, the donor's own falloff in gold
    group           cloned from the donor, 77 parameters

The remaining difference was that stock's diffuse is near-greyscale (R ~ G ~ B, mean 175/166/162)
and the fork's was strongly hued (165/145/102). In this engine the tint regions are selected from
paint-mask channels - `magnum_colours` in this same file already notes that PatternTintBaseColor0/1/2
correspond to paint-mask RGB - so a diffuse with a strong channel imbalance can skew that selection
and flatten what the tint does.

And the recolour earned nothing anyway: the magenta test proved the ramp supplies the colour. That
is how the game itself makes colour variants - one greyscale base texture, many tint groups.

`fork()` now takes `tint_only=True` (CLI `--tint-only`), which copies the stock diffuse verbatim and
leaves the colour entirely to the shader. Both pumpkins were re-forked that way; their `_C` is now
byte-identical to the stock mask, and the gold comes from the ramp.

If this still renders smooth, stop tuning this path. The player reports the skin was once "animated
and gold" via the effect route (`fit_magnum_effect` / `magnum_colours`, the machinery behind the
working Lightning Magnum), with the detail lost because the overlay shell was inflated. That is a
known-good starting point on this machine and a better use of the next attempt than another guess
at the tint.

## Two ramps, two jobs: the teeth are ramp B (2026-09-18)

Keeping the stock diffuse (`fork --tint-only`) and letting the gold ramp colour it produced a
genuine golden pumpkin with its carving intact - the recoloured diffuse had been the problem all
along. What was still missing was the teeth, and the reason is that a skin has TWO base ramps and
they are not interchangeable. Normalising the stock pumpkin's highlights to their own hue:

    ramp A   (1.000, 0.472, 0.000)   saturation 1.00   the pumpkin body
    ramp B   (1.000, 0.843, 0.600)   saturation 0.40   the pale carved teeth

Recolouring BOTH to gold made the teeth exactly the same colour as the body, which is precisely
what "the definition is missing" looked like. `RECOLOUR_CHANNELS = ('A',)`: only the body ramp
takes the new colour, and ramp B keeps the artist's ivory, so pale teeth read against gold.

Installed result for the fork - ramp A gold, ramp B untouched:

    A  0.156/0.103/0.020   0.609/0.402/0.079   1.000/0.660/0.130
    B  0.140/0.055/0.061   0.596/0.338/0.107   0.663/0.559/0.398

The Magnum route was investigated and is not the right tool here. `magnum_colours` colours through
PatternTint, which needs a paint mask naming each region: the Magnum template (group 3246) sets
`PatternTintMask` to `Weapons_Magnum_PM.dds` and keeps BaseTint neutral (0.018/0.5/0.5), whereas
the pumpkin's mask is `white.dds` - blank. There is no `*_PM` texture for the pumpkin anywhere in
the client, so pattern tint would paint it one flat colour. The base ramps already provide the two
regions this model needs, which is what the stock skin uses them for.

## The tint REPLACES the diffuse - settled by two flat tests (2026-09-18)

Recorded because it was got wrong twice in opposite directions.

    flat magenta ramp -> the mask renders magenta
    flat white ramp   -> the mask renders white

A multiply would have let the diffuse through in both cases. It does not: whatever the ramp says,
that is the colour. The diffuse contributes luminance and detail only.

The consequence matters for the whole approach: **an authored colour texture cannot drive the
colour of a skin on this path.** Scott painted a gold mask with white teeth and red gums, it was
encoded to 1024 DXT5 and installed, and with a white identity ramp the model rendered pure white -
the painted colours never reached the screen. The art is kept at
`work/pumpkin-source/authored-gold-1024.dds`; it is still the right source if the PatternTint route
is ever taken, because its distinct colours would define the mask regions cleanly, which the
greyscale stock diffuse cannot.

The texture pipeline itself is worth keeping, since neither PIL nor ImageMagick is available here
(`convert` is Windows' own disk utility):

  * WIC through PowerShell decodes a webp (`System.Windows.Media.Imaging.BitmapDecoder`), rescales,
    and copies out Bgra32.
  * `skinmaker.encode_dxt5(w, h, rgba, mips=True)` in h1z1_devhub emits a complete DDS with mips.
    It needs the devhub folder on `sys.path` - it imports `pack2tool`.
  * Colours verified after the round trip by counting texels: white 22.8%, gums 6.4%, gold 32.6%.

## Superseded: the multiply theory (2026-09-18)

Scott supplied a hand-painted gold texture in the stock UV layout - gold body with wood grain,
white teeth, red gums. That settles the colour question by removing it from the shader entirely.

Pipeline for it, since neither PIL nor ImageMagick is available here:

  * WIC through PowerShell decodes the webp (`System.Windows.Media.Imaging.BitmapDecoder`),
    rescales to 1024 and copies out Bgra32.
  * `skinmaker.encode_dxt5(w, h, rgba, mips=True)` in h1z1_devhub emits a complete DDS with a full
    mip chain. Note it needs `sys.path` to include the devhub folder - it imports `pack2tool`.
  * Verified after the round trip: white 22.8%, red gums 6.4%, gold body 32.6% - the authored
    colours survive DXT5. Installed at 1024x1024 with 11 mips, against the stock 512 DXT1.

**The tint multiplies the diffuse.** Every observation fits that and nothing else does:

    stock grey diffuse x orange ramp      -> orange body, cream teeth      (the shipped skin)
    stock grey diffuse x gold ramp        -> gold with carving intact      (the good build)
    recoloured gold diffuse x gold ramp   -> washed out, smooth            (gold x gold)
    recoloured gold diffuse x dark ramp   -> near black                    (gold x dark)

Which is why recolouring the diffuse was always wrong: it multiplied the skin's colour twice. With
an authored colour texture the identity for a multiply is WHITE, so the fork's ramp is now
(1, 1, 1) at every stop and the painted colours come through untouched. That is also why a flat
ramp costs nothing here - all the shading is painted into the texture.

`state/skin-diagnostic.json` carries it: `{"hue": [1, 1, 1], "flat": true}`. Reverting to a tinted
greyscale base is `tune-skin1315.py --reset`.

## Restored to the known-good gold, and why to stop here (2026-09-18)

Recolouring only ramp A rendered the mask dark maroon. That disproved the A/B reading: ramp B's
shadow stop is (0.140, 0.055, 0.061) and it dominates the visible surface, so B is the body. Both
ramps gold is the only configuration that has ever produced a good golden pumpkin on screen.

Installed and left alone:

    diffuse   the stock greyscale SurvivorMale_Head_PumpkinMask_C.dds, byte-identical
    ramp A    0.156/0.103/0.020  0.609/0.402/0.079  1.000/0.660/0.130
    ramp B    0.129/0.085/0.017  0.660/0.436/0.086  1.000/0.660/0.130

What is actually established, after a long and largely wrong sequence:

  * The tint REPLACES the diffuse - proved twice, flat magenta and flat white both rendered the
    model in that colour. The diffuse contributes luminance and detail only.
  * Recolouring the diffuse is therefore pointless and actively harmful; `--tint-only` is correct.
  * Custom group ids, appearance records, the fork chain and the attachment path are all sound.
  * Two base tint regions cannot separate the teeth on this model. Both ramps read as one surface.

The remaining gap - genuinely white teeth - needs a third input, which means the PatternTint route:
a painted RGB paint mask in `PatternTintMask`, `ShowPatternTint` enabled, the three region colours
from the registry, and BaseTint neutralised the way the Magnum template does it (0.018/0.5/0.5).
Scott's painted texture at `work/pumpkin-source/authored-gold-1024.dds` is the right source for
that mask because its colours separate cleanly; the greyscale stock diffuse does not, and a
luminance threshold over it is meaningless (23.4% of it is pure-white UV padding).

Do not tune the ramps again. Either paint the mask and take the PatternTint route, or accept the
current gold.

## PatternTint with a painted paint mask (2026-09-18)

Scott painted the region mask - yellow body, red gums, blue teeth - which is the one input the base
tint could never supply. Two base ramps read as a single surface on this model; three regions need
a mask.

The shipped `Weapons_Magnum_PM.dds` sets the convention: PURE single channels, 52.4% green / 29.7%
blue / 10.1% red / 7.7% black, with essentially no blended texels. Scott's yellow is R+G, which the
engine never uses, so the painted regions are remapped to clean channels on import:

    yellow body -> RED    PatternTintBaseColor0   #dfb03a gold
    red gums    -> GREEN  PatternTintBaseColor1   #cc2222 red
    blue teeth  -> BLUE   PatternTintBaseColor2   #f2efe6 ivory

Encoded at 1024 DXT5 with mips; after the round trip the regions hold at 58.2% / 4.2% / 10.1% with
only 0.4% bleed at boundaries. `pattern_tint_group()` builds the group the way the Magnum template
does: `ShowPatternTint` on, `PatternTintMask` pointed at the painted file, the three colours set,
the competing layers off, their textures black, and BaseTint dropped to the template's near-neutral
(0.018 / 0.5 / 0.5) so it stops fighting.

A fork takes this route when its registry entry has `paintMask`; without one it falls back to the
base ramps.

Two traps found on the way:

  * `import_build` rewrites each skin's `skin.json` from the devhub build every run, so editing it
    is pointless. Anything meant to survive belongs in `registry.json`; region colours now live
    there as `regionColours` and are applied in `skins()`.
  * `import_build` replaces a skin folder with `temporary.replace(folder)`, which on Windows fails
    if the target exists. An interrupted run left `<key>.tmp` orphaned and the real folder gone;
    renaming the temp back repaired it. Worth making that replace non-destructive.

## Regions and shading are two separate jobs (2026-09-18)

The painted mask worked: gold body, red gums, white teeth rendered as three genuinely independent
colours for the first time, which two base ramps could never do. What it lost was the shading - the
mask came out flat and cartoon-like, with the wrinkles and carving gone.

The cause was copying the Magnum template's BaseTint wholesale. Its stops are (0.018, 0.5, 0.5):
near-flat, because a Magnum's form reads from its own maps. On this model the BaseTint ramp was the
ONLY source of tonal variation, so flattening it flattened the mask.

So the two layers do two different jobs and both are needed:

    PatternTint   hue per region, from the painted mask
    BaseTint      shading, in NEUTRAL GREY so it shades without re-tinting

`PATTERN_BASE_TINT` is now a greyscale ramp following the donor's own falloff -
0.156 / 0.609 / 1.000 - rather than the Magnum's flat grey. Same falloff that was established as
the donor's tonal structure, just with no hue in it, leaving colour entirely to PatternTint.

## BaseTint is bypassed on pattern-tinted texels (2026-09-18)

Proved in game, not reasoned: with `ShowPatternTint` on, changing BaseTint from the Magnum's flat
(0.018 / 0.5 / 0.5) to a full greyscale ramp (0.156 / 0.609 / 1.000) produced no visible change
whatsoever. The two layers do not combine. A masked texel takes its pattern colour flat, which is
why the whole mask went cartoon-like the moment the mask covered everything.

Each layer can do exactly one of the two jobs:

    PatternTint   separate colours per region, flat
    BaseTint      shading and carving, one colour family

So they are given different parts of the model, using the mask's fourth state - black, no region:

    black  85.5%  the body        -> BaseTint's gold ramp, carving intact
    green   4.4%  the gums        -> flat #cc2222
    blue   10.2%  the teeth       -> flat #f2efe6

The body is the part that needs shading and it is most of the model; the teeth and gums are small
features where a flat colour reads fine. The painted mask was rebuilt with the body left black and
`fork_group` now runs first so the base ramp keeps its gold, with `pattern_tint_group` layered on
top for the two features.

## The animation: a masked material effect (2026-09-18)

The Dev Hub skin-source package states the split plainly: "Base paint uses native appearance
groups; animation uses a material effect", and "meshSize is a surface offset in metres, not weapon
length. The local Magnum test uses 0.0015."

The effect is a `Multiscroll` (template `Skin_Backlog_Geometric_Lines_02_TilingTint`, id 1219) with
scrolling pattern textures, a flow map, and - the part that matters - a `maskTexture` plus a
`maskSelector` vector4 that picks which CHANNEL of that mask the overlay runs on.

It was previously switched off for forked skins for a good reason, recorded in the code: the
devhub effect ships `maskTexture = white_square.dds`, meaning apply everywhere, so it buried the
skin underneath. brightness1 31.89 blew the gold pumpkin white; 4.2 with a dark gradient left v2
almost black.

Two separate masks now, because they do different jobs and `PatternTintMask` is already occupied:

    _PM.dds   pattern regions   body black (BaseTint shades it), gums green, teeth blue
    _EM.dds   effect region     body RED, everything else black

`fit_masked_effect()` points the effect at the `_EM` mask with `maskSelector` 1/0/0/0, meshSize
0.0015 so the shell sits just above the surface rather than inflating around it, and brightness
6.0 / 3.0 - far below the 31.89 that washed it out, because the animation is a sheen over the gold
rather than the colour itself.

A forked skin now gets its effect only once it has an `effectMask` in the registry; without one the
effect stays off, which keeps the old failure from coming back by default.

Layering, which is what was asked for:

    gold body      BaseTint's recoloured ramp, shaded, carving intact
    teeth / gums   PatternTint flat colours, placed by the painted mask
    animation      Multiscroll over the body only, tinting nothing

## Tuning the sheen (2026-09-18)

First masked build: the mouth glowed and the body went dark olive. The mask was right - the mouth is
the part the effect mask EXCLUDES, so the contrast was the giveaway. What was wrong was the effect's
own colour: the devhub template's tints are red (1.000, 0.059, 0.059), authored for a red skin, and
over gold that reads as a dark muddy wash rather than a highlight.

A sheen has to be the colour of the light, not of a different skin:

    tint1           1.000 / 0.870 / 0.550     warm gold
    tint2           1.000 / 0.950 / 0.820     pale gold
    brightness1/2   2.400 / 1.200             31.89 blew it white, 6.0 still dulled the gold
    bloomReduction  8.000
    flowAmount      0.180

Three numbers control how it reads and they are independent of every colour decision: brightness1
and brightness2 for strength, flowAmount for how much it churns. They live in `fit_masked_effect`.

## Importing a Dev Hub skin-source package (2026-09-18)

`import_build` reads a devhub BUILD - whole renumbered tables. A skin SOURCE package is different:
originals, metadata and a `skin-project.json` describing one skin against a stock actor.
`import-skin-source1315.py` turns one into a library entry, limited to the straightforward case
that already works in game - a stock actor with an animated effect and no forked model, which is
the same path the Lightning Magnum uses.

First import: the Nomad No Face Helmet. Everything it needs was already in the client -
`Material_LavaCracks_01.dds`, `No_Flow.dds`, `White_Mask.dds`, both NoFace actors, the stock icon,
and base item 6421 (class 25000, slot 1, and a proper `Survivor<gender>_` placeholder, unlike the
pumpkin). So it required no new assets at all, only registration:

    item 20214 / recipe 20215     prototype 6604 (item sharing the actor model)
    effect 9156                   Multiscroll, lava cracks, meshSize forced 0.0015
    appearance                    stock group 2576, per gender, models 11446 / 11447

Two things worth keeping:

  * **Effect-only skins.** The non-forked branch always built a pattern-tint group, which needs
    three region colours and threw without them. A skin whose whole look is the overlay now keeps
    the stock actor's appearance group instead - inventing a flat pattern colour under an animated
    effect just gives it something to fight.
  * **`REWARD_ITEM_MATERIAL_EFFECT_ID` is a column of AcctItemConversions, not
    ClientItemDefinitions.** The conversion row carries it: `30067^20215^0^20214^0^1^9156^0^`.

Also fixed a latent data-loss bug that bit twice while doing this. `_store` did
`rmtree(folder); temporary.replace(folder)`, and on Windows a directory rename fails if the target
still exists - a handle or scanner holding the tree for a moment after rmtree is enough. Both times
it left `<key>.tmp` orphaned with the real folder gone, once for the Golden Pumpkin and once for
the Golden Ape. `_swap()` now renames the existing tree aside first, restores it if the move fails,
and only deletes it once the new one is in place.

## The attachment's first three u32s: tint, composite effect, material effect (2026-09-25)

Read from a memory dump of the running client (`dump-client-exe.py`, image base 0x140000000):

- Reader 0x140e140a0 fills strings at +0x0 (model), +0x60 (texture alias), +0xc0 (tint alias),
  +0x120 (decal alias), then u32s at +0x180, +0x184, +0x188, +0x18c (slot), +0x190 (item),
  +0x194 (group), the record-id set at +0x1a0 and a bool at +0x198.
- The attach path (0x141082a93..0x141082bd0) passes them to the character's virtual +0x530:
  +0x180 by value, **+0x184 and +0x188 by pointer**, then slot, item, group and the bool. That is
  ClientProtocol_1080's attachmentSchema order - tintId, compositeEffectId, effectId - which h1emu
  fills with the item's EFFECT_ID (the 2016 animated skins: Infernal 16, Golden 21, Bliss 1362...).
- The +0x530 body is behind the client's obfuscation thunks and was not followed further.

So `equipment1315.writeAttachment` sends a skin's material effect (its menu conversion's
REWARD_ITEM_MATERIAL_EFFECT_ID, via `appearance-groups1315.effectFor`) as the third u32. This is
how a skin's animation reaches the zone; confirm in game. `Z1BR_ZONE_SKIN_EFFECTS=0` turns it off.

## Moderator Menu layouts (2026-09-25)

Recovered by running each reader in an emulator (unicorn) over the decrypted dump, after checking the
method on GameTimeSync 0x141468a00 and the sky 0x140e2e910. Byte widths proven, meanings as marked.
Builders: `modmenu-packets1315.cjs`; the menu: `modmenu1315.cjs` + `modmenu1315.html` (gateway /modmenu).
Emulation scripts (explore.py <reader> <ctor|0> <hex header>) were left in the fork session's scratchpad.

- **ClientUpdate.UpdateLocation `11 0a 00`**, 38 bytes: reader 0x1400a0524 (body 0x140e1bca0), consumer
  0x140ef8d24. `vec4 position | vec4 rotation | u8 apply (non-zero moves the local player, 0x140ef8d95) |
  u8 moveState (player+0x5d0) | u8 triggerLoadingScreen (client+0x38991, waits for world-ready again)`.
  Same-zone teleport = `1,0,0`.
- **UpdateWeatherData `b7`**: reader 0x140e4aab0 = opcode, then the sky reader 0x140e2e910 (the
  SendZoneDetails block) into client+0x37670, applied by 0x1400fad8a. `b7 | writeSky()`.
- **ShowSystemMessage `3c`**, 14 bytes + text: reader 0x1400f0ea7. `u32 stringId (only if the text is
  empty) | string | u32 | u8 colour (0 red 1 green 2 blue 3 yellow 4 white, 0x140ee4330)`. The display
  0x140f7b930 drops an identical repeat within 5 s.
- **cUiPacketIdHudMessage `18 1a`**, 34 bytes: reader 0x1400b42a9, `GamePopupMessage` with locale ids
  only: `u64 | u32 titleStringId | u32 | u32 bodyStringId | u32 x3`. No free text.
- **cUiPacketIdExecuteScript `18 07`**: reader 0x1400ef39a, `string script | u32 n | n x u32`.
- **ClientUpdate.ItemDelete `11 04 00`**, 28 bytes: reader 0x1400bb513. `u64 characterId (local ->
  HandleItemDelete 0x1411e6c00) | u64 itemGuid | u32 | u32 | u8`. 1080 had only the two guids.
- **AddSimpleNpc `81`**, 75 bytes: reader 0x1400dc209, apply 0x141284800 / 0x14101cf90. `u64 id | u8 |
  vec3 position | vec3 rotation | u32 | u64 (actor+0x3d8) | u32 modelId (Models.txt, if > 0) | vec4
  scale | u32 | u8 | f32 health`. No transientId in 1315.
- **AddLightweightNpc `c3`**, 215 bytes with empty strings: reader 0x1400720f7, ctor 0x1400faabf. Field
  order in the builder `lightweight()`; attachedObject (+151) must be 0 (non-zero adds 43 bytes).
  **AddLightweightVehicle `c4`** (reader 0x14009bd03) = that block + `u64 | u32 | u32 | u16 flags(0) |
  u32 sequenceTime | u8 | string` = 242 bytes. Vehicles.txt 1337 is "Observer" (type 10, control 4 like
  the parachute): the game's own flying spectator vehicle.
- **Character.RemovePlayer `0f 01`**, 12 bytes: `u64 id | u16 0` (not 1: removes at once, vtable+0x1e0).
- **Mount.MountResponse `64 02`**, 74 bytes + strings (reader 0x1400aaa5b, handler 0x1410b3ce0);
  **Mount.DismountResponse `64 04`**, 26 bytes. Both in the builder.
- **Character.UpdateCharacterState `0f 0a`**, 22 bytes: `u64 id | u64 stateBits | u32 gameTime` (reader
  0x1400b3e71, apply 0x141093d80). The client SETS these bits and clears the rest, so bit 0 (visible)
  must always be sent. Names from the client's table at 0x1427986e4: 25 Invincibility, 26 SafeLanding,
  28 UserMovementDisabled, 29 Flying, 31 GmHidden, 32 GriefInvulnerability, 33 DevFlag, 35 Invulnerable,
  36 FriendlyFireImmunity. Whether Flying lifts gravity is NOT verified.
  `0f 3f` UpdateCharacterStateDelta, 38 bytes: `u64 id | u64 | u64 setBits | u64 clearBits | u32 gameTime`.
- **Client position updates** (inbound, reliable channel 2, no opcode): h1emu's packed positionUpdate.
  2026-09-25 captures decode the combat spawn to exactly (-120, 24.88, -450). flags&0x20 is not a plain
  float heading in 1315 (the menu takes the facing from movement).
- Not found: a world composite-effect packet (the menu's Effects stay disabled). `cAdminCommandPacketIdNoclip`
  (09/0a subtype word 0x04a0) is most likely client-to-server only.

### The game's own host panel (ADMIN_PANEL, press O) - 2026-09-25

- New UI (usenewui=1): Lua runs from `client\UI\ScriptsBase.bin` (precompiled Lua 5.1, 36 scripts, the
  scripts.txt order); the exe reads no Lua from the packs. The old Lua windows, their InGameBrowser and
  ASInvoke have no movie under the new UI. The CommandHotkeys.xml / CommandAliases.xml systems are absent
  from this exe. ExecuteScript 18 07 (handler 0x141775629) calls a named Lua function `A:B` with numbers
  only - it cannot open widgets.
- ADMIN_PANEL (BRWidgetDefinitions id 103, AdminPanel.gfx) = the organized-play host panel. Action
  `ToggleHostPanel` (Generic, bound to O) -> EVENT_TOGGLE_HOST_PANEL (0x140f4416d) -> UIRoot
  `UIState_InGame.handleToggleAdminPanel` -> opens when `UIBindingOrganizedPlay.IsModerator()` (native
  0x1416ddb30) = role >= 3. Role = u32 at [0x14476df38]+0x10904, read from the SendSelf player blob at
  **len - 16** (reader 0x140e16d80, write 0x140e18285) - playerData() byte 825 of the template. No later
  packet changes it. IsInHostedGame = role != 0.
- Buttons -> **OrganizedGameRequest `09 59 00`** (serializer 0x14128f420): `u32 cmd | u64 guid | f32 x4 |
  string | u32 arg | u32 0`; cmd 3 message, 4 kick, 6 hour, 8 vehicle max, 9 summon, 11/12 gas paused/on
  (and 1 goto, 2 teleport, 5 observer, 7 hourpause, 10 gas centre, 13 end, 14 start, 15 spawn item from
  /host). Mod/block/start/end/auto-start -> `/whitelist` -> **`d0 | u8 sub | u32 worldId | string name |
  u32 perm | tail`** (sub 1 add / 2 remove with perm 1 owner, 2 moderator, 3 block; 4 start (tail string +
  u32); 5 end; 6 kick; 7 broadcast (tail string); 8 hour (tail u32); 12 auto start (tail u8); 13 vehicle max).
- Player list = UI table Participants(Guid, Name), filled by **Spectator `cf 02 00`** (only with role >= 3,
  0x140ef1a7b): `u32 listType 0 | u32 n | n x entry | u32 0`, entry 84 bytes with empty strings (builder
  `participants()`). The client never asks: push it on joins and leaves.
- Server -> panel: `bb 1e 00 | u8 paused`; hour from GameTimeSync; OrganizedGameMessage `09 5a 00` (handler
  0x14174b930: `u32 stringId | u32 | u32 x3 | string | string x3 | u64 | u8 refresh`) always shows a
  localized message - not sent.
- **AddWorldCommand `09 3e 00 | string name`** registers a server command in the client table
  (__sendworldcommand 0x14172c8b0); typed `/name args` then sends ExecuteCommand `09 40 00 | u32
  flhash(UPPER(name)) | string args`. A name the client already has locally is refused (AdminCommands.log).

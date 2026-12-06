You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Run the tests with `php artisan test` (a single file: `php artisan test path/to/Test.php`). PHP 8.5, Composer and Bun are installed and the dependencies are already in place; the frontend is built with `bun run build`. The tests use an in-memory SQLite database. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in .claude/CLAUDE.md (with the rules in .claude/rules/ and the skills in .claude/skills/); read them before you start.

Resolve this issue:

# Birthday reminders for animals

## Request

Reported through support (MON-906545). A user celebrates the birthday of their dogs each year and would like Monica to remind them of it, the same way it reminds them of a contact's birthday.

## Current state

An animal is an entity whose template (`Animal`, `Basic animal`) has a **Date of birth** field of type `RecurringDate`. Most of the work already exists on the backend:

- `Reminder::remindable()` is a morph that already accepts `Contact`, `Entity` and `Group`.
- `SetFieldValues` takes a `Contact|Entity|LifeEvent` record and a `$reminders` array keyed by field id, and creates or removes the `field_value` reminder of a date.
- `tests/Unit/Actions/SetFieldValuesTest.php` already builds an animal entity.

What is missing is the screen. `resources/views/app/vaults/entities/form.blade.php` passes `:reminder="null"` to `x-field-input`, so `x-field-reminder` is never drawn on an entity, and nobody can ask for the reminder. Contacts get it through `contacts/_section.blade.php`, which passes `$field['reminder']`.

## Expected

On an entity whose template has a recurring date (an animal's date of birth, an adoption date), the date field offers the same reminder control as on a contact. The reminder then appears in the vault's reminders and sends its notification like any other.

## To check

- The entity view model has to supply the reminder state of each date field, as the contact view model does.
- The entity page shows the reminder once it is set.
- The API and MCP tools that write entity field values accept the same reminder input as the contact ones, if they do not already.

Related: #6089, #4690.

## Interface the change must expose

**Classes**
- `App\ViewModels\Vaults\FieldReminderBlock` replaces `App\ViewModels\Vaults\ContactReminderBlock` (same public methods: `isOn()`, `repeat()`, `mark()`, …). Its constructor takes the named arguments `user`, `record` (`App\Models\Contact|App\Models\Entity|null`, replacing `contact`), `field`, `reminder`.

**Constructor signatures**
- `App\Actions\CreateEntity::__construct()`: new optional named argument `reminders` (array keyed by field id, in the shape `App\Actions\SetFieldValues` already takes: `on`, `recurs`, `cadence`, `interval`, `time`, `timezone`, `name`).
- `App\Actions\UpdateEntity::__construct()`: new optional named arguments `reminders` (same shape) and `keptReminderFieldIds` (list of field ids whose reminder is left as it is).

**Model**
- Relation `App\Models\Entity::reminders()` (`MorphMany` of `App\Models\Reminder` through `remindable`).

**API**
- `PUT /api/v1/vaults/{vault}/entities/{entity}` (and the create endpoint) accept `reminders`, keyed by field id, in the shape the contact section endpoint takes: an object with `cadence`, `interval`, `time`, `timezone`, `name`, or `null` to take the reminder away. Leaving `reminders` out keeps the reminder. A key naming a field that is not a date answers `422` under the key `reminders`.
- Reminder resources (`GET /api/v1/vaults/{vault}/reminders`) carry a new attribute `data.*.attributes.entity`: `{id: <entity uuid>, name}` when the reminder is about an entity, else `null`. For such a reminder `attributes.contact` is `null` and `links.self` is `null`. The `about` filter accepts `entity`, and the unfiltered list includes entity reminders.
- Reminder occurrence resources (`GET /api/v1/vaults/{vault}/reminder-occurrences`) carry a new attribute `data.*.attributes.entity` with the same shape.

**Web**
- Routes `entities.create` / `entities.update` accept `reminders[{field id}]` as the date panel posts it for a contact (`on`, `repeat` such as `yearly:2` or `once`, `time`, `timezone`, `name`). A reminder asked for on a date left empty is refused with a session error under the key `fields`.
- The entity form (`entities.edit`) draws the existing reminder control on date fields (it shows `Remind me about this date`).
- Route `reminders.show` for a reminder about an entity shows the entity name and links to `entities.show` and `entities.edit`; route `reminders.destroy` then redirects to `entities.show` of that entity.

**View models**
- `App\ViewModels\Vaults\EntityFormViewModel::pages()`: each field array gains the key `reminder`: a `FieldReminderBlock` for a field that can drive a reminder (date, recurring date), also when no entity exists yet, and `null` for any other field.
- `App\ViewModels\Vaults\EntityViewModel::sections()`: each field array gains the key `reminderMark` (`string|null`): non-null only for a date that carries a reminder.
- `App\ViewModels\Vaults\ReminderViewModel`: new method `entity(): ?array` returning at least the keys `name`, `typeName` (the plural name of the entity type), `url` (route `entities.show`) and `indexUrl` (route `entities.index`), or `null` when the reminder is not about an entity. `contact()` is `null` for such a reminder and `editDateUrl()` is the route `entities.edit` of the entity.
- `App\ViewModels\Vaults\ReminderRow` for a reminder about an entity: `recordName()` is the entity name, `recordUrl()` the route `entities.show`, `deleteUrl()` the route `reminders.destroy` (`vault`, `reminder`), `avatarUrl()` `null`.

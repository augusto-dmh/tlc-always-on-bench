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

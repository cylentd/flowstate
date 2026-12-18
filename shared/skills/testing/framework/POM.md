# Page object model

Use this for tests that drive a UI. A pure rule, parser or service test needs no page object: call the code.

## Compose three levels

| Object | Owns | Scoped to | Returns |
|---|---|---|---|
| Component | Locators and operations of one repeated widget | The root locator it is given | Locators, other components |
| Page | One screen: its components and its own controls | The page | Components, locators |
| Application | Navigation between pages, when a flow crosses them | One browser context | Pages |

Add a level only when a test uses it. One screen with no repeated widget is one page object.

## Keep three jobs apart

| Job | Lives in | Never |
|---|---|---|
| Data setup | Builders, API clients, fixtures | Clicks through screens to create state |
| Operations | Page and component methods named for user intent | Asserts a business outcome or sleeps |
| Observable assertions | The test body, on locators or returned values | Hides inside an operation |

The one exception is the setup error a building block raises when a named given-state is wrong (rulebook.md 4.7.7).

## Example (pytest with Playwright)

`orders_api`, `a_cart` and `app_url` stand for the repo's own client, builder and address fixtures.

```python
from uuid import uuid4

import pytest
from playwright.sync_api import Locator, Page, expect


class CartLine:
    def __init__(self, root: Locator):
        self.quantity = root.get_by_role("spinbutton", name="Quantity")
        self.total = root.get_by_test_id("line-total")

    def set_quantity(self, value: int) -> None:
        self.quantity.fill(str(value))
        self.quantity.press("Tab")


class CartPage:
    def __init__(self, page: Page):
        self.page = page
        self.cart = page.get_by_role("list", name="Cart")

    def line(self, sku: str) -> CartLine:
        return CartLine(self.cart.get_by_test_id(f"cart-line-{sku}"))


@pytest.fixture
def owned_cart(orders_api, a_cart, worker_id, request):
    cart_data = a_cart(
        owner=f"{worker_id}-{uuid4().hex}",
        lines=[
            {"sku": "SKU-1", "quantity": 1, "unit_price_cents": 1000},
            {"sku": "SKU-10", "quantity": 1, "unit_price_cents": 2300},
        ],
    )
    cart = orders_api.create(cart_data)
    request.addfinalizer(lambda: orders_api.delete(cart.id))
    return cart


def test_line_total_follows_quantity(page, app_url, owned_cart):
    cart = CartPage(page)
    page.goto(f"{app_url}/carts/{owned_cart.id}")

    cart.line("SKU-1").set_quantity(3)

    expect(cart.line("SKU-1").total).to_have_text("$30.00")
```

What to copy:

- **Scoped locators.** Each cart row has a test ID derived from its SKU, such as `cart-line-SKU-1`. The exact ID still selects one row when `SKU-10` is present. Each component searches within that row. Use test IDs first, then roles and labels (rulebook.md 4.4.5).
- **Owned data.** Each test invocation creates a cart with a unique owner and explicit starting prices and quantities. `addfinalizer` is registered right after creation, so a failed test still cleans up, and it deletes only that ID.
- **Expected value in the test.** `$30.00` comes from the requirement: 3 at $10.00. The page object never computes it.
- **Realistic action.** The test types and tabs as a user does. It touches no shared account, port or file.

`worker_id` comes from pytest-xdist. Without xdist, any per-run unique value does the job.

## Extending

Search the repo's building blocks first (its `## Testing` section names them). Each locator is defined in one object. A new object ships with its own small test and a catalog entry (references/design.md section 5).

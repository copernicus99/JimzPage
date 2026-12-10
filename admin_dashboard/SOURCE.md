# Source and extraction

These dashboards were adapted for JimzPage from the owner's repository:

https://github.com/copernicus99/Tile_Solver_Thingy

Source commit: `f04b7808d93077ad631e744a3b7c6689705ae4f3`.

- `visitor_traffic.py`: visit grouping, Eastern-time periods, traffic summaries, and snapshot structure became `traffic.py`.
- `maintenance_dashboard.py`: normalized health checks, snapshot validation, and aggregation became `maintenance.py`.
- `templates/admin_visitor_traffic.html`: traffic tables, filters, and grouped visits became `templates/traffic.html`, with external JavaScript.

The JimzPage application, collection checks, authentication, visual styling,
Apache configuration, installation script, and regression tests are specific to
this destination. Solver database, worker, payment, Stripe, SMTP, and Nginx
dependencies were removed. The public portfolio's existing HTML, CSS,
JavaScript, and assets were not edited.

The maintenance attention summary renders all actionable states, including
critical, unknown, and stale, rather than only the source template's warnings.
Traffic accepts Apache combined/combinedvhost records instead of the source's
Nginx format. Repeated homepage visits alone are not treated as proof of bots.

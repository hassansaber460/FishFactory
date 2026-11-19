# FishFactory
An integrated Fish Factory ERP system built with Django and Django REST Framework to manage factory operations, inventory, purchasing, production, sales, workforce, finance, and business partnerships.
# FishFactory ERP

**An Integrated Enterprise Resource Planning System for Fish Processing and Manufacturing Facilities.**

FishFactory ERP is a comprehensive management system designed to digitize and centralize the daily operations of fish factories. It provides an integrated platform for managing business operations, tracking inventory, monitoring production, handling financial transactions, and managing workforce activities.

The system aims to replace disconnected spreadsheets and manual processes with a structured, reliable, and scalable ERP solution.

## Key Features

- **Core Management:** Products, fish species, sizes, grades, units of measurement, currencies, and exchange rates.
- **Companies & Suppliers:** Customer and supplier management, contact information, and account tracking.
- **Human Resources:** Employee records, salaries, advances, work assignments, travel records, and settlements.
- **Fleet & Fishing Operations:** Vessel management, fishing trips, catches, and transportation.
- **Purchasing:** Purchase invoices, supplier prices, and receiving operations.
- **Inventory Management:** Warehouses, storage locations, batches, stock movements, reservations, and adjustments.
- **Production Management:** Production orders, input and output tracking, freezing operations, and packaging.
- **Sales Management:** Sales invoices, customer transactions, pending operations, and sales costs.
- **Financial Management:** Cash and bank accounts, payments, expenses, settlements, financial transactions, and accounting journal entries.
- **Partnership Management:** Partnership agreements, ownership shares, profit calculations, and distributions.
- **Shipping & Logistics:** Shipments, delivery tracking, and shipment documentation.
- **Maintenance:** Equipment, maintenance orders, spare parts, and operational cost centers.
- **Audit & Data Migration:** Activity tracking and structured migration of historical Excel data.

## Technology Stack

- Python
- Django
- Django REST Framework
- Relational Database (PostgreSQL recommended)
- RESTful APIs

## Architecture

The project follows a modular Django architecture, with each business domain implemented as an independent application.

```text
FishFactory/
├── core/
├── parties/
├── hr/
├── fleet/
├── purchasing/
├── inventory/
├── production/
├── sales/
├── finance/
├── partnerships/
├── shipping/
├── maintenance/
├── users/
└── audit/
```

Each application has its own models and responsibilities while maintaining relationships with other applications through Django ORM.

## Deployment

The initial deployment target is an on-premises server inside the factory, allowing management to access the system through the local network.

The architecture is designed to support future API integrations and additional business capabilities.

## Project Goals

- Centralize factory operations in one integrated system.
- Improve inventory accuracy and traceability.
- Track company and employee financial accounts.
- Improve production and operational visibility.
- Reduce manual spreadsheet-based workflows.
- Provide reliable historical records and audit trails.
- Support management decisions through structured operational data.

## Project Status

**Development – Initial ORM and Database Architecture**

The database foundation is being developed and reviewed against existing Excel-based business records. Models, relationships, validation rules, APIs, and operational workflows will be implemented and tested progressively.

---

*FishFactory ERP – One Integrated System for Managing Fish Factory Operations.*

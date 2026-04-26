"""
Database Models and Operations - SQL Server
Re-exports from models_sqlserver for backward compatibility.
Original SQLite version backed up as models_sqlite_backup.py.
"""

from database.models_sqlserver import (
    SQLServerConnection as DatabaseConnection,
    FileManifestModel,
    CompanyModel,
    SnapshotModel,
    SignalModel,
    AlertModel,
    ArchiveModel,
    FinancialResultsModel,
    EodPricesModel,
    EodPricesHistoryModel,
    CorporateActionsModel,
    DatabaseInitializer,
)

__all__ = [
    'DatabaseConnection',
    'FileManifestModel',
    'CompanyModel',
    'SnapshotModel',
    'SignalModel',
    'AlertModel',
    'ArchiveModel',
    'FinancialResultsModel',
    'EodPricesModel',
    'EodPricesHistoryModel',
    'CorporateActionsModel',
    'DatabaseInitializer',
]

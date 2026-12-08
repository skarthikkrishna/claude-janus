# Data retention for closed accounts

R1: When an account is closed, its data is kept for 30 days and then deleted.
R2: Deleted means removed from the primary database.
R3: During the 30 days the owner can reopen the account and get everything back.
R4: A nightly job does the deletion.
R5: Invoices are kept for 7 years for tax reasons.
R6: The account's owner gets an email 3 days before deletion.
R7: Support staff can see closed accounts during the 30 days, read only.

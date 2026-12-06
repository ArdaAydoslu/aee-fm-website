ALTER TABLE transfers ADD COLUMN transfer_status TEXT NOT NULL DEFAULT 'official' CHECK (transfer_status IN ('rumor','talks','agreed','official','failed'));

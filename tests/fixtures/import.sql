\copy formula_one_roundentry (id,car_number,round_id,team_driver_id,api_id) FROM 'tests/fixtures/db/roundentrys.csv' WITH CSV HEADER;
\copy formula_one_sessionentry (id,position,is_classified,status,detail,points,is_eligible_for_points,grid,time,fastest_lap_rank,laps_completed,round_entry_id,session_id,api_id) FROM 'tests/fixtures/db/sessionentrys.csv' WITH CSV HEADER;
\copy formula_one_lap (id,number,position,time,average_speed,session_entry_id,is_entry_fastest_lap,is_deleted,api_id) FROM 'tests/fixtures/db/laps.csv' WITH CSV HEADER;
\copy formula_one_pitstop (id,number,duration,local_timestamp,lap_id,session_entry_id,api_id) FROM 'tests/fixtures/db/pitstops.csv' WITH CSV HEADER;

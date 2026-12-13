// Only the Python server invokes this helper. Credentials travel over stdin.
import {argon2Sync} from 'node:crypto';
import {readFileSync} from 'node:fs';

const {password, salt} = JSON.parse(readFileSync(0, 'utf8'));
const key = argon2Sync('argon2id', {
  message: Buffer.from(password, 'utf8'),
  nonce: Buffer.from(salt, 'base64'),
  memory: 19456, passes: 2, parallelism: 1, tagLength: 32
});
process.stdout.write(key);

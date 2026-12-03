import React from 'react';
import { loginErrorMessage } from './LoginPage';

// LoginPage imports the router, the auth context and the wordmark; only its message function is under test here.
jest.mock('react-router-dom', () => ({ useNavigate: () => () => {}, Link: ({ children }) => children }), { virtual: true });
jest.mock('../contexts/AuthContext', () => ({ useAuth: () => ({ login: jest.fn() }) }));
jest.mock('@/components/brand/FloraGroveWordmark', () => ({ FloraGroveWordmark: () => null }), { virtual: true });

const fail = (status, detail) => ({ response: { status, data: { detail } } });

test('too many tries says to wait, not that the password is wrong', () => {
  const msg = loginErrorMessage(fail(429, { code: 'rate_limited', message: 'Too many tries. Wait a few minutes and try again.' }));
  expect(msg).toBe('Too many tries. Wait a few minutes and try again.');
  expect(msg).not.toMatch(/email and password/i);
});

test('a wrong password still says so in the words the server sent', () => {
  expect(loginErrorMessage(fail(401, 'Invalid email or password'))).toBe('Invalid email or password');
});

test('a dropped connection says it could not reach the server', () => {
  expect(loginErrorMessage(new Error('Network Error'))).toMatch(/couldn’t reach FloraGrove/);
});

test('a server fault is not blamed on the person', () => {
  expect(loginErrorMessage(fail(500, 'boom'))).toMatch(/our side/);
});

test('an input the server rejected falls back to checking the email and password', () => {
  expect(loginErrorMessage(fail(422, [{ msg: 'too long' }]))).toMatch(/Check your email and password/);
});

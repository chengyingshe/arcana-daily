"""Stable public error codes; legacy error text remains for older clients."""
import re

ERROR_CODES = {
    '账号已被封禁，无法登录': 'account_disabled',
    '用户名或密码错误': 'invalid_credentials',
    '邮箱或密码错误': 'invalid_credentials',
    '验证码无效或已过期': 'invalid_verification_code',
    '不支持的登录方式': 'unsupported_provider',
    '登录状态已过期或无效，请返回登录页重新登录': 'oauth_state_expired',
    '登录状态校验失败，请返回登录页重新登录': 'oauth_state_invalid',
    '第三方授权失败，请返回登录页重试': 'oauth_authorization_failed',
    '该第三方账号已绑定到其他用户': 'oauth_account_already_bound',
    '绑定链接已过期，请返回登录页重新登录': 'oauth_link_expired',
    '未绑定该账号': 'oauth_account_not_bound',
    '这是您唯一的登录方式，请先设置密码或绑定其他账号后再解绑': 'last_login_method',
    '积分调整不能为 0': 'credit_adjustment_zero',
    '用户不存在': 'user_not_found',
    '积分余额不能为负数': 'negative_credit_balance',
    '管理员不能停用自己': 'admin_cannot_disable_self',
    '指定兑换码时只能生成一个': 'custom_code_quantity_invalid',
    '有效期必须包含时区': 'timezone_required',
    '兑换码已存在': 'redeem_code_exists',
    '兑换码不存在': 'redeem_code_not_found',
    '已被兑换的兑换码不能删除': 'redeem_code_used',
    'Failed to send verification code': 'verification_send_failed',
    'Invalid or expired verification code': 'invalid_verification_code',
    'Verification code sent recently, please wait': 'verification_rate_limited',
    'Invalid or expired refresh token': 'invalid_refresh_token',
    'Invalid refresh token': 'invalid_refresh_token',
    'User not found': 'user_not_found',
    'Old password is incorrect': 'old_password_incorrect',
    'Not authenticated': 'authentication_required',
    'Invalid token payload': 'invalid_token',
    'Could not validate credentials': 'invalid_token',
    'User not found or inactive': 'account_unavailable',
    'Administrator access required': 'admin_required',
}


def error_payload(detail, status):
    payload = dict(detail) if isinstance(detail, dict) else {'error': detail}
    if 'code' not in payload:
        message = payload.get('error', '')
        code = ERROR_CODES.get(message) if isinstance(message, str) else None
        if not code and isinstance(message, str) and re.fullmatch(r'[a-z][a-z0-9_ ]*', message):
            code = message.replace(' ', '_')
        payload['code'] = code or {401: 'authentication_required', 403: 'forbidden', 404: 'not_found', 422: 'validation_error', 429: 'rate_limited'}.get(status, 'request_failed')
    return payload

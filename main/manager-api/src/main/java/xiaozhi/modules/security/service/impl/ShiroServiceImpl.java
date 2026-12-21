package xiaozhi.modules.security.service.impl;

import java.util.List;

import org.springframework.stereotype.Service;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;

import lombok.AllArgsConstructor;
import xiaozhi.modules.security.dao.SysUserTokenDao;
import xiaozhi.modules.security.entity.SysUserTokenEntity;
import xiaozhi.modules.security.service.ShiroService;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.dao.SysUserRoleDao;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.entity.SysUserRoleEntity;

@AllArgsConstructor
@Service
public class ShiroServiceImpl implements ShiroService {
    private final SysUserDao sysUserDao;
    private final SysUserTokenDao sysUserTokenDao;
    private final SysUserRoleDao sysUserRoleDao;

    @Override
    public SysUserTokenEntity getByToken(String token) {
        return sysUserTokenDao.getByToken(token);
    }

    @Override
    public SysUserEntity getUser(Long userId) {
        return sysUserDao.selectById(userId);
    }

    @Override
    public List<Integer> getUserExtraRoleTypes(Long userId) {
        return sysUserRoleDao.selectList(new QueryWrapper<SysUserRoleEntity>()
                .select("role_type")
                .eq("user_id", userId))
                .stream()
                .map(SysUserRoleEntity::getRoleType)
                .toList();
    }
}
